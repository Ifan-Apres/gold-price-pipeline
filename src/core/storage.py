from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Sequence

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.core.config import now_utc_iso
from src.core.models import (
    FetchStrategy,
    GoldPriceRecord,
    Granularity,
    ProductType,
    QuarantineRecord,
    ScrapeResult,
    ScrapeStatus,
)

GOLD_PRICE_COLUMNS = (
    "price_date",
    "scraped_at_utc",
    "source_id",
    "product_type",
    "brand",
    "series",
    "weight_gram",
    "customer_buy_price_idr",
    "customer_buyback_price_idr",
    "price_per_gram_buy_idr",
    "price_per_gram_buyback_idr",
    "spread_idr",
    "spread_pct",
    "granularity",
    "source_currency",
    "raw_label",
    "fetch_strategy",
)

GOLD_PRICE_ARROW_SCHEMA = pa.schema(
    [
        pa.field("price_date", pa.string(), nullable=False),
        pa.field("scraped_at_utc", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("product_type", pa.string(), nullable=False),
        pa.field("brand", pa.string(), nullable=False),
        pa.field("series", pa.string(), nullable=False),
        pa.field("weight_gram", pa.float64(), nullable=False),
        pa.field("customer_buy_price_idr", pa.int64(), nullable=True),
        pa.field("customer_buyback_price_idr", pa.int64(), nullable=True),
        pa.field("price_per_gram_buy_idr", pa.float64(), nullable=True),
        pa.field("price_per_gram_buyback_idr", pa.float64(), nullable=True),
        pa.field("spread_idr", pa.int64(), nullable=True),
        pa.field("spread_pct", pa.float64(), nullable=True),
        pa.field("granularity", pa.string(), nullable=False),
        pa.field("source_currency", pa.string(), nullable=False),
        pa.field("raw_label", pa.string(), nullable=False),
        pa.field("fetch_strategy", pa.string(), nullable=False),
    ]
)


class StorageManager:
    """Idempotent SQLite/Parquet/CSV storage + failure/anomaly quarantine manager."""

    def __init__(
        self,
        *,
        sqlite_path: Path,
        parquet_path: Path,
        csv_path: Path,
        quarantine_dir: Path,
    ) -> None:
        self.sqlite_path = Path(sqlite_path)
        self.parquet_path = Path(parquet_path)
        self.csv_path = Path(csv_path)
        self.quarantine_dir = Path(quarantine_dir)

        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self.parquet_path.parent.mkdir(parents=True, exist_ok=True)
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)

        self._init_schema()
        self.bootstrap_from_parquet_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.sqlite_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS gold_prices (
                        price_date TEXT NOT NULL,
                        scraped_at_utc TEXT NOT NULL,
                        source_id TEXT NOT NULL,
                        product_type TEXT NOT NULL,
                        brand TEXT NOT NULL,
                        series TEXT NOT NULL,
                        weight_gram REAL NOT NULL,
                        customer_buy_price_idr INTEGER,
                        customer_buyback_price_idr INTEGER,
                        price_per_gram_buy_idr REAL,
                        price_per_gram_buyback_idr REAL,
                        spread_idr INTEGER,
                        spread_pct REAL,
                        granularity TEXT NOT NULL,
                        source_currency TEXT NOT NULL,
                        raw_label TEXT NOT NULL,
                        fetch_strategy TEXT NOT NULL,
                        updated_at_utc TEXT NOT NULL,
                        PRIMARY KEY (price_date, source_id, brand, series, weight_gram, granularity)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_gold_prices_date_source
                    ON gold_prices (price_date, source_id)
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS scrape_runs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        run_id TEXT NOT NULL,
                        run_type TEXT NOT NULL,
                        executed_at_utc TEXT NOT NULL,
                        price_date TEXT NOT NULL,
                        source_id TEXT NOT NULL,
                        status TEXT NOT NULL,
                        valid_count INTEGER NOT NULL,
                        quarantined_count INTEGER NOT NULL,
                        latency_ms REAL NOT NULL,
                        fetch_strategy TEXT,
                        error_message TEXT,
                        metadata_json TEXT
                    )
                    """
                )

    def upsert_records(self, records: Sequence[GoldPriceRecord]) -> int:
        """Idempotent UPSERT. Empty sequences are a no-op so prior valid cache is preserved."""
        if not records:
            return 0

        now_ts = now_utc_iso()
        sql = """
            INSERT INTO gold_prices (
                price_date, scraped_at_utc, source_id, product_type, brand, series,
                weight_gram, customer_buy_price_idr, customer_buyback_price_idr,
                price_per_gram_buy_idr, price_per_gram_buyback_idr,
                spread_idr, spread_pct, granularity, source_currency,
                raw_label, fetch_strategy, updated_at_utc
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(price_date, source_id, brand, series, weight_gram, granularity)
            DO UPDATE SET
                scraped_at_utc = excluded.scraped_at_utc,
                product_type = excluded.product_type,
                customer_buy_price_idr = excluded.customer_buy_price_idr,
                customer_buyback_price_idr = excluded.customer_buyback_price_idr,
                price_per_gram_buy_idr = excluded.price_per_gram_buy_idr,
                price_per_gram_buyback_idr = excluded.price_per_gram_buyback_idr,
                spread_idr = excluded.spread_idr,
                spread_pct = excluded.spread_pct,
                source_currency = excluded.source_currency,
                raw_label = excluded.raw_label,
                fetch_strategy = excluded.fetch_strategy,
                updated_at_utc = excluded.updated_at_utc
        """
        rows = [
            (
                r.price_date,
                r.scraped_at_utc,
                r.source_id,
                r.product_type.value,
                r.brand,
                r.series,
                r.weight_gram,
                r.customer_buy_price_idr,
                r.customer_buyback_price_idr,
                r.price_per_gram_buy_idr,
                r.price_per_gram_buyback_idr,
                r.spread_idr,
                r.spread_pct,
                r.granularity.value,
                r.source_currency,
                r.raw_label,
                r.fetch_strategy.value,
                now_ts,
            )
            for r in records
        ]

        with closing(self._connect()) as conn:
            with conn:
                conn.executemany(sql, rows)
        return len(rows)

    def record_scrape_run(self, run_id: str, run_type: str, result: ScrapeResult) -> None:
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO scrape_runs (
                        run_id, run_type, executed_at_utc, price_date, source_id,
                        status, valid_count, quarantined_count, latency_ms,
                        fetch_strategy, error_message, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        run_type,
                        result.executed_at_utc,
                        result.price_date,
                        result.source_id,
                        result.status.value,
                        len(result.records),
                        len(result.quarantined),
                        result.latency_ms,
                        result.fetch_strategy.value if result.fetch_strategy else None,
                        result.error,
                        json.dumps(result.metadata, ensure_ascii=False, default=str),
                    ),
                )

    def save_quarantine(
        self,
        quarantined_records: Sequence[QuarantineRecord],
        *,
        source_id: str,
        price_date: str,
        status: ScrapeStatus | None = None,
        raw_snapshot: Any = None,
        error: str | None = None,
    ) -> Path | None:
        if not quarantined_records and raw_snapshot is None and error is None:
            return None

        target_dir = self.quarantine_dir / price_date
        target_dir.mkdir(parents=True, exist_ok=True)
        ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        file_path = target_dir / f"{source_id}_{ts_slug}.json"

        payload = {
            "source_id": source_id,
            "price_date": price_date,
            "saved_at_utc": now_utc_iso(),
            "status": status.value if status else None,
            "error": error,
            "quarantined_count": len(quarantined_records),
            "quarantined_records": [q.model_dump(mode="json") for q in quarantined_records],
            "raw_snapshot": raw_snapshot,
        }
        tmp_path = file_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp_path, file_path)
        return file_path

    def persist_scrape_result(
        self,
        run_id: str,
        run_type: str,
        result: ScrapeResult,
    ) -> dict[str, Any]:
        """Persist valid rows (never wiping existing cache on empty/failed runs), save quarantine, log run."""
        upserted = self.upsert_records(result.records)

        quarantine_path: Path | None = None
        should_quarantine = (
            bool(result.quarantined)
            or result.raw_snapshot_on_failure is not None
            or result.status in (ScrapeStatus.FAILED, ScrapeStatus.ANOMALY_QUARANTINED)
        )
        if should_quarantine:
            quarantine_path = self.save_quarantine(
                result.quarantined,
                source_id=result.source_id,
                price_date=result.price_date,
                status=result.status,
                raw_snapshot=result.raw_snapshot_on_failure,
                error=result.error,
            )

        self.record_scrape_run(run_id, run_type, result)
        return {
            "source_id": result.source_id,
            "upserted": upserted,
            "quarantine_file": str(quarantine_path) if quarantine_path else None,
        }

    def load_all_records(self) -> list[GoldPriceRecord]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT {", ".join(GOLD_PRICE_COLUMNS)}
                FROM gold_prices
                ORDER BY price_date ASC, source_id ASC, brand ASC, series ASC, weight_gram ASC, granularity ASC
                """
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> GoldPriceRecord:
        return GoldPriceRecord(
            price_date=row["price_date"],
            scraped_at_utc=row["scraped_at_utc"],
            source_id=row["source_id"],
            product_type=ProductType(row["product_type"]),
            brand=row["brand"],
            series=row["series"],
            weight_gram=float(row["weight_gram"]),
            customer_buy_price_idr=row["customer_buy_price_idr"],
            customer_buyback_price_idr=row["customer_buyback_price_idr"],
            granularity=Granularity(row["granularity"]),
            source_currency=row["source_currency"],
            raw_label=row["raw_label"],
            fetch_strategy=FetchStrategy(row["fetch_strategy"]),
        )

    def get_previous_valid_prices(
        self,
        before_date: str,
        *,
        granularity: Granularity = Granularity.DAILY,
    ) -> dict[tuple[str, str, str, float], GoldPriceRecord]:
        """Return most recent valid record strictly before `before_date` per product_key."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT {", ".join(GOLD_PRICE_COLUMNS)}
                FROM (
                    SELECT *,
                           ROW_NUMBER() OVER (
                               PARTITION BY source_id, brand, series, weight_gram
                               ORDER BY price_date DESC, updated_at_utc DESC
                           ) AS rn
                    FROM gold_prices
                    WHERE price_date < ? AND granularity = ?
                )
                WHERE rn = 1
                """,
                (before_date, granularity.value),
            ).fetchall()

        result: dict[tuple[str, str, str, float], GoldPriceRecord] = {}
        for row in rows:
            rec = self._row_to_record(row)
            result[rec.product_key] = rec
        return result

    def export_clean_datasets(self) -> tuple[Path, Path]:
        """Atomically export clean gold_prices table to Parquet and CSV using strict Arrow schema."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT {", ".join(GOLD_PRICE_COLUMNS)}
                FROM gold_prices
                ORDER BY price_date ASC, source_id ASC, brand ASC, series ASC, weight_gram ASC, granularity ASC
                """
            ).fetchall()

        pylist = [
            {col: row[col] for col in GOLD_PRICE_COLUMNS}
            for row in rows
        ]
        table = pa.Table.from_pylist(pylist, schema=GOLD_PRICE_ARROW_SCHEMA)

        parquet_tmp = self.parquet_path.with_suffix(".parquet.tmp")
        pq.write_table(table, parquet_tmp, compression="snappy")
        os.replace(parquet_tmp, self.parquet_path)

        df = pd.DataFrame(pylist, columns=list(GOLD_PRICE_COLUMNS))
        for int_col in ("customer_buy_price_idr", "customer_buyback_price_idr", "spread_idr"):
            df[int_col] = pd.array(df[int_col].tolist(), dtype="Int64")

        csv_tmp = self.csv_path.with_suffix(".csv.tmp")
        df.to_csv(csv_tmp, index=False, encoding="utf-8")
        os.replace(csv_tmp, self.csv_path)

        return self.parquet_path, self.csv_path

    def bootstrap_from_parquet_if_empty(self) -> int:
        """Rebuild SQLite gold_prices table from tracked Parquet if SQLite is empty."""
        if not self.parquet_path.exists():
            return 0
        with closing(self._connect()) as conn:
            count = int(conn.execute("SELECT COUNT(*) FROM gold_prices").fetchone()[0])
        if count > 0:
            return 0

        table = pq.read_table(self.parquet_path)
        rows = table.to_pylist()
        if not rows:
            return 0

        records = [
            GoldPriceRecord(
                price_date=row["price_date"],
                scraped_at_utc=row["scraped_at_utc"],
                source_id=row["source_id"],
                product_type=ProductType(row["product_type"]),
                brand=row["brand"],
                series=row["series"],
                weight_gram=float(row["weight_gram"]),
                customer_buy_price_idr=row["customer_buy_price_idr"],
                customer_buyback_price_idr=row["customer_buyback_price_idr"],
                granularity=Granularity(row["granularity"]),
                source_currency=row["source_currency"],
                raw_label=row["raw_label"],
                fetch_strategy=FetchStrategy(row["fetch_strategy"]),
            )
            for row in rows
        ]
        return self.upsert_records(records)

    def load_records_by_date(
        self,
        price_date: str,
        *,
        granularity: Granularity = Granularity.DAILY,
    ) -> list[GoldPriceRecord]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT {", ".join(GOLD_PRICE_COLUMNS)}
                FROM gold_prices
                WHERE price_date = ? AND granularity = ?
                ORDER BY source_id ASC, brand ASC, series ASC, weight_gram ASC
                """,
                (price_date, granularity.value),
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def load_peer_records_for_dates(
        self,
        exclude_source_id: str,
        start_date: str,
        end_date: str,
        *,
        granularity: Granularity = Granularity.DAILY,
    ) -> list[GoldPriceRecord]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT {", ".join(GOLD_PRICE_COLUMNS)}
                FROM gold_prices
                WHERE source_id != ? AND price_date BETWEEN ? AND ? AND granularity = ?
                ORDER BY price_date ASC, source_id ASC
                """,
                (exclude_source_id.strip().lower(), start_date, end_date, granularity.value),
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def get_source_date_ranges(self) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT source_id, granularity, COUNT(*) AS row_count,
                       MIN(price_date) AS min_date, MAX(price_date) AS max_date
                FROM gold_prices
                GROUP BY source_id, granularity
                ORDER BY source_id ASC, granularity ASC
                """
            ).fetchall()
        return [dict(row) for row in rows]
