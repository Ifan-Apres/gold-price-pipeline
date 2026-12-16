from src.core.base_scraper import BaseScraper
from src.core.config import load_settings, now_utc_iso
from src.core.models import (
    FetchStrategy,
    Granularity,
    ProductType,
    RawPriceRecord,
    ScrapeStatus,
)
from src.core.storage import StorageManager
from src.sources.registry import build_default_registry
from run_backfill import execute_backfill_pipeline
from run_daily import execute_daily_pipeline


class _HealthyMockAdapter(BaseScraper):
    supports_backfill = True

    def __init__(self, source_id: str, buy: int, buyback: int, settings) -> None:
        super().__init__(
            source_id,
            FetchStrategy.JSON_API,
            settings=settings,
            retry_wait_multiplier=0.0,
            polite_delay_seconds=0.0,
        )
        self._buy = buy
        self._buyback = buyback

    def fetch_daily(self):
        return {"buy": self._buy, "buyback": self._buyback}

    def parse_daily(self, raw_payload, price_date: str) -> list[RawPriceRecord]:
        return [
            RawPriceRecord(
                price_date=price_date,
                scraped_at_utc=now_utc_iso(),
                source_id=self.source_id,
                product_type=ProductType.DIGITAL_GOLD,
                brand="PLATFORM_SPOT",
                series="REGULER",
                weight_gram=1.0,
                customer_buy_price_idr=raw_payload["buy"],
                customer_buyback_price_idr=raw_payload["buyback"],
                raw_label=f"{self.source_id} 1g",
                fetch_strategy=self.fetch_strategy,
            )
        ]

    def fetch_backfill(self, start_date: str, end_date: str):
        return [
            {"date": start_date, "buy": self._buy - 5000, "buyback": self._buyback - 5000},
            {"date": end_date, "buy": self._buy, "buyback": self._buyback},
        ]

    def parse_backfill(self, raw_payload, start_date: str, end_date: str) -> list[RawPriceRecord]:
        return [
            RawPriceRecord(
                price_date=row["date"],
                scraped_at_utc=now_utc_iso(),
                source_id=self.source_id,
                product_type=ProductType.DIGITAL_GOLD,
                brand="PLATFORM_SPOT",
                series="REGULER",
                weight_gram=1.0,
                customer_buy_price_idr=row["buy"],
                customer_buyback_price_idr=row["buyback"],
                granularity=Granularity.DAILY,
                raw_label=f"{self.source_id} backfill {row['date']}",
                fetch_strategy=self.fetch_strategy,
            )
            for row in raw_payload
        ]


class _CrashMockAdapter(BaseScraper):
    def fetch_daily(self):
        raise RuntimeError("Simulated HTML structure failure")

    def parse_daily(self, raw_payload, price_date: str) -> list[RawPriceRecord]:
        return []


def test_default_registry_contains_locked_stubs():
    registry = build_default_registry()
    assert registry.get("logammulia").run_daily(price_date="2026-12-16").status == ScrapeStatus.DISABLED_WAF_BLOCKED
    assert registry.get("pluang").run_daily(price_date="2026-12-16").status == ScrapeStatus.DISABLED_WAF_BLOCKED
    assert registry.get("sakumas").run_daily(price_date="2026-12-16").status == ScrapeStatus.DEFERRED_ORIGIN_DOWN


def test_daily_pipeline_fail_soft_isolation_and_anomaly_quarantine(tmp_path):
    settings = load_settings(data_dir_override=tmp_path)
    storage = StorageManager(
        sqlite_path=settings.sqlite_db_path,
        parquet_path=settings.parquet_path,
        csv_path=settings.csv_path,
        quarantine_dir=settings.quarantine_dir,
    )
    registry = build_default_registry(settings)

    # 3 healthy competitors + 1 crashing + 1 extreme anomaly (>15% off median)
    registry.register(_HealthyMockAdapter("src_a", 2217000, 2144000, settings))
    registry.register(_HealthyMockAdapter("src_b", 2226000, 2153000, settings))
    registry.register(_HealthyMockAdapter("src_c", 2257000, 2189000, settings))
    registry.register(_HealthyMockAdapter("src_rogue", 3100000, 2900000, settings))
    registry.register(
        _CrashMockAdapter(
            "src_crash",
            FetchStrategy.HTML_SEMANTIC,
            settings=settings,
            retry_wait_multiplier=0.0,
            polite_delay_seconds=0.0,
        )
    )

    results = execute_daily_pipeline(
        registry,
        storage,
        settings,
        price_date="2026-12-16",
        selected_sources=[
            "logammulia",
            "pluang",
            "sakumas",
            "src_a",
            "src_b",
            "src_c",
            "src_rogue",
            "src_crash",
        ],
    )
    by_id = {r.source_id: r for r in results}

    assert by_id["logammulia"].status == ScrapeStatus.DISABLED_WAF_BLOCKED
    assert by_id["pluang"].status == ScrapeStatus.DISABLED_WAF_BLOCKED
    assert by_id["sakumas"].status == ScrapeStatus.DEFERRED_ORIGIN_DOWN
    assert by_id["src_a"].status == ScrapeStatus.OK
    assert by_id["src_b"].status == ScrapeStatus.OK
    assert by_id["src_c"].status == ScrapeStatus.OK
    assert by_id["src_rogue"].status == ScrapeStatus.ANOMALY_QUARANTINED
    assert by_id["src_crash"].status == ScrapeStatus.FAILED

    saved = storage.load_all_records()
    assert {r.source_id for r in saved} == {"src_a", "src_b", "src_c"}
    assert settings.parquet_path.exists()
    assert settings.csv_path.exists()


def test_backfill_pipeline_execution_and_unsupported_guard(tmp_path):
    settings = load_settings(data_dir_override=tmp_path)
    storage = StorageManager(
        sqlite_path=settings.sqlite_db_path,
        parquet_path=settings.parquet_path,
        csv_path=settings.csv_path,
        quarantine_dir=settings.quarantine_dir,
    )
    registry = build_default_registry(settings)
    registry.register(_HealthyMockAdapter("treasury", 2217000, 2144000, settings))

    res_ok = execute_backfill_pipeline(
        registry,
        storage,
        settings,
        source_id="treasury",
        start_date="2026-12-10",
        end_date="2026-12-16",
    )
    assert res_ok.status == ScrapeStatus.OK
    assert len(res_ok.records) == 2

    res_unregistered = execute_backfill_pipeline(
        registry,
        storage,
        settings,
        source_id="unknown_source",
        start_date="2026-12-10",
        end_date="2026-12-16",
    )
    assert res_unregistered.status == ScrapeStatus.FAILED
