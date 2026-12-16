import csv
import json

import pandas as pd
import pyarrow.parquet as pq

from src.core.models import (
    FetchStrategy,
    GoldPriceRecord,
    Granularity,
    ProductType,
    ScrapeResult,
    ScrapeStatus,
)
from src.core.storage import StorageManager


def _make_storage(tmp_path) -> StorageManager:
    return StorageManager(
        sqlite_path=tmp_path / "gold_prices.db",
        parquet_path=tmp_path / "gold_prices.parquet",
        csv_path=tmp_path / "gold_prices.csv",
        quarantine_dir=tmp_path / "quarantine",
    )


def _record(
    *,
    price_date: str = "2026-12-16",
    source_id: str = "galeri24",
    buy: int | None = 2354000,
    buyback: int | None = 2175000,
    granularity: Granularity = Granularity.DAILY,
    series: str = "REGULER",
) -> GoldPriceRecord:
    return GoldPriceRecord(
        price_date=price_date,
        scraped_at_utc=f"{price_date}T02:30:00Z",
        source_id=source_id,
        product_type=ProductType.PHYSICAL_BAR,
        brand="LOTUS_ARCHI",
        series=series,
        weight_gram=1.0,
        customer_buy_price_idr=buy,
        customer_buyback_price_idr=buyback,
        granularity=granularity,
        raw_label=f"{source_id} {series} 1g",
        fetch_strategy=FetchStrategy.JSON_API,
    )


def test_idempotent_upsert_and_granularity_coexistence(tmp_path):
    storage = _make_storage(tmp_path)
    r_daily_v1 = _record(buy=2350000, buyback=2170000, granularity=Granularity.DAILY)
    r_daily_v2 = _record(buy=2354000, buyback=2175000, granularity=Granularity.DAILY)
    r_monthly = _record(buy=2300000, buyback=None, granularity=Granularity.MONTHLY)

    storage.upsert_records([r_daily_v1])
    storage.upsert_records([r_daily_v2, r_monthly])

    loaded = storage.load_all_records()
    assert len(loaded) == 2
    daily_row = next(r for r in loaded if r.granularity == Granularity.DAILY)
    monthly_row = next(r for r in loaded if r.granularity == Granularity.MONTHLY)
    assert daily_row.customer_buy_price_idr == 2354000
    assert monthly_row.customer_buyback_price_idr is None


def test_parquet_and_csv_roundtrip_preserves_nullable_ints(tmp_path):
    storage = _make_storage(tmp_path)
    r_full = _record(buy=2354000, buyback=2175000, series="FULL")
    r_sell_only = _record(buy=2354000, buyback=None, series="SELL_ONLY")

    storage.upsert_records([r_full, r_sell_only])
    pq_path, csv_path = storage.export_clean_datasets()

    assert pq_path.exists()
    assert csv_path.exists()

    table = pq.read_table(pq_path)
    assert table.num_rows == 2
    assert str(table.schema.field("customer_buyback_price_idr").type) == "int64"
    df_pq = table.to_pandas()
    sell_only_row = df_pq[df_pq["series"] == "SELL_ONLY"].iloc[0]
    assert pd.isna(sell_only_row["customer_buyback_price_idr"])

    with csv_path.open(encoding="utf-8", newline="") as f:
        csv_rows = {row["series"]: row for row in csv.DictReader(f)}

    assert csv_rows["FULL"]["customer_buy_price_idr"] == "2354000"
    assert csv_rows["FULL"]["customer_buyback_price_idr"] == "2175000"
    assert csv_rows["FULL"]["spread_idr"] == "179000"
    assert csv_rows["SELL_ONLY"]["customer_buy_price_idr"] == "2354000"
    assert csv_rows["SELL_ONLY"]["customer_buyback_price_idr"] == ""
    assert csv_rows["SELL_ONLY"]["spread_idr"] == ""


def test_cache_protection_on_failed_run_and_previous_prices_lookup(tmp_path):
    storage = _make_storage(tmp_path)

    prev_rec = _record(price_date="2026-12-15", source_id="treasury", buy=2200000, buyback=2130000)
    today_rec = _record(price_date="2026-12-16", source_id="treasury", buy=2217197, buyback=2144097)

    storage.persist_scrape_result(
        "run_1",
        "daily",
        ScrapeResult(
            source_id="treasury",
            status=ScrapeStatus.OK,
            price_date="2026-12-15",
            executed_at_utc="2026-12-15T02:30:00Z",
            fetch_strategy=FetchStrategy.JSON_API,
            records=[prev_rec],
        ),
    )
    storage.persist_scrape_result(
        "run_2",
        "daily",
        ScrapeResult(
            source_id="treasury",
            status=ScrapeStatus.OK,
            price_date="2026-12-16",
            executed_at_utc="2026-12-16T02:30:00Z",
            fetch_strategy=FetchStrategy.JSON_API,
            records=[today_rec],
        ),
    )

    # Subsequent failure on 2026-12-16 MUST NOT delete valid 2026-12-16 data
    fail_info = storage.persist_scrape_result(
        "run_3",
        "daily",
        ScrapeResult(
            source_id="treasury",
            status=ScrapeStatus.FAILED,
            price_date="2026-12-16",
            executed_at_utc="2026-12-16T08:00:00Z",
            fetch_strategy=FetchStrategy.JSON_API,
            error="HTTP 503",
            raw_snapshot_on_failure="upstream error",
        ),
    )
    assert fail_info["upserted"] == 0
    assert fail_info["quarantine_file"] is not None

    q_payload = json.loads(open(fail_info["quarantine_file"], encoding="utf-8").read())
    assert q_payload["error"] == "HTTP 503"
    assert q_payload["raw_snapshot"] == "upstream error"

    all_recs = storage.load_all_records()
    assert len(all_recs) == 2

    prev_map = storage.get_previous_valid_prices("2026-12-16")
    assert prev_map[prev_rec.product_key].price_date == "2026-12-15"
    assert prev_map[prev_rec.product_key].customer_buy_price_idr == 2200000


def test_bootstrap_sqlite_from_parquet_when_db_missing(tmp_path):
    storage1 = _make_storage(tmp_path)
    storage1.upsert_records(
        [
            _record(price_date="2026-12-15", source_id="treasury", buy=2200000, buyback=2130000),
            _record(price_date="2026-12-16", source_id="galeri24", buy=2354000, buyback=None, series="SELL_ONLY"),
        ]
    )
    storage1.export_clean_datasets()

    # Delete SQLite DB and re-initialize StorageManager pointing at same parquet_path
    storage1.sqlite_path.unlink()
    storage2 = _make_storage(tmp_path)
    restored = storage2.load_all_records()
    assert len(restored) == 2
    assert {r.source_id for r in restored} == {"treasury", "galeri24"}
