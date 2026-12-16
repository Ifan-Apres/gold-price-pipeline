import json

import httpx
import pytest

from src.core.models import (
    FetchStrategy,
    GoldPriceRecord,
    Granularity,
    ProductType,
    ScrapeResult,
    ScrapeStatus,
)
from src.core.storage import StorageManager
from src.reporting.alerts import dispatch_webhook_alerts, evaluate_alerts, format_alert_markdown
from src.reporting.summary import SummaryGenerator


def _rec(
    *,
    price_date: str = "2026-12-16",
    source_id: str,
    product_type: ProductType,
    brand: str,
    series: str,
    weight_gram: float,
    buy: int | None,
    buyback: int | None,
) -> GoldPriceRecord:
    return GoldPriceRecord(
        price_date=price_date,
        scraped_at_utc=f"{price_date}T03:00:00Z",
        source_id=source_id,
        product_type=product_type,
        brand=brand,
        series=series,
        weight_gram=weight_gram,
        customer_buy_price_idr=buy,
        customer_buyback_price_idr=buyback,
        granularity=Granularity.DAILY,
        raw_label=f"{source_id} {brand} {series} {weight_gram}g",
        fetch_strategy=FetchStrategy.JSON_API,
    )


def test_summary_generator_apple_to_apple_spread_brand_and_dod(tmp_path):
    storage = StorageManager(
        sqlite_path=tmp_path / "gold.db",
        parquet_path=tmp_path / "gold.parquet",
        csv_path=tmp_path / "gold.csv",
        quarantine_dir=tmp_path / "quarantine",
    )

    prev_recs = [
        _rec(
            price_date="2026-12-15",
            source_id="pegadaian",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="TABUNGAN_EMAS",
            weight_gram=0.01,
            buy=22470,
            buyback=21790,
        ),
        _rec(
            price_date="2026-12-15",
            source_id="treasury",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="REGULER",
            weight_gram=1.0,
            buy=2207000,
            buyback=2134000,
        ),
    ]
    today_recs = [
        _rec(
            source_id="pegadaian",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="TABUNGAN_EMAS",
            weight_gram=0.01,
            buy=22570,
            buyback=21890,
        ),
        _rec(
            source_id="treasury",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="REGULER",
            weight_gram=1.0,
            buy=2217197,
            buyback=2144097,
        ),
        _rec(
            source_id="galeri24",
            product_type=ProductType.PHYSICAL_BAR,
            brand="ANTAM",
            series="REGULER",
            weight_gram=1.0,
            buy=2500000,
            buyback=2175000,
        ),
        _rec(
            source_id="indogold",
            product_type=ProductType.PHYSICAL_BAR,
            brand="ANTAM",
            series="TAHUN_2026",
            weight_gram=1.0,
            buy=2484000,
            buyback=2240000,
        ),
        _rec(
            source_id="galeri24",
            product_type=ProductType.PHYSICAL_BAR,
            brand="GALERI_24",
            series="REGULER",
            weight_gram=1.0,
            buy=2380000,
            buyback=2190000,
        ),
        _rec(
            source_id="pegadaian",
            product_type=ProductType.PHYSICAL_BAR,
            brand="UBS",
            series="REGULER",
            weight_gram=1.0,
            buy=2420000,
            buyback=None,
        ),
    ]
    storage.upsert_records(prev_recs + today_recs)

    results = [
        ScrapeResult(
            source_id="pegadaian",
            status=ScrapeStatus.OK,
            price_date="2026-12-16",
            executed_at_utc="2026-12-16T03:00:00Z",
            fetch_strategy=FetchStrategy.JSON_API,
            records=[today_recs[0], today_recs[5]],
        ),
        ScrapeResult(
            source_id="logammulia",
            status=ScrapeStatus.DISABLED_WAF_BLOCKED,
            price_date="2026-12-16",
            executed_at_utc="2026-12-16T03:00:00Z",
            error="Akamai 403",
        ),
    ]

    reports_dir = tmp_path / "reports"
    summary = SummaryGenerator().generate(
        price_date="2026-12-16",
        results=results,
        storage=storage,
        reports_dir=reports_dir,
    )

    assert (reports_dir / "daily_summary_2026-12-16.json").exists()
    assert (reports_dir / "daily_summary_2026-12-16.md").exists()
    assert (reports_dir / "latest_summary.json").exists()
    assert (reports_dir / "latest_summary.md").exists()

    # Pegadaian 0.01g must be scaled to 1g spread: (22570 - 21890) / 0.01 = 68000.0 (NEVER 680!)
    dig_items = {i["source_id"]: i for i in summary["digital_gold_benchmark"]["items"]}
    assert dig_items["pegadaian"]["spread_per_gram_idr"] == pytest.approx(68000.0)
    assert dig_items["pegadaian"]["dod_buy_idr"] == pytest.approx(10000.0)
    assert dig_items["treasury"]["price_per_gram_buy_idr"] == pytest.approx(2217197.0)

    antam_dist = {d["source_id"]: d for d in summary["brand_comparison"]["ANTAM"]["distributors"]}
    assert set(antam_dist.keys()) == {"galeri24", "indogold"}
    assert summary["alert_required"] is False

    md = (reports_dir / "latest_summary.md").read_text(encoding="utf-8")
    assert "Rp 68.000" in md
    assert "DISABLED_WAF_BLOCKED" in md


def test_alerts_ignore_disabled_and_trigger_on_failed_or_quarantined():
    summary = {
        "price_date": "2026-12-16",
        "health_matrix": [
            {"source_id": "logammulia", "status": "DISABLED_WAF_BLOCKED", "error": "403"},
            {"source_id": "pluang", "status": "DISABLED_WAF_BLOCKED", "error": "403"},
            {"source_id": "sakumas", "status": "DEFERRED_ORIGIN_DOWN", "error": "522"},
            {"source_id": "pegadaian", "status": "OK", "error": None},
        ],
    }
    assert evaluate_alerts(summary) == []

    summary["health_matrix"].append(
        {"source_id": "anekalogam", "status": "FAILED", "valid_count": 0, "quarantined_count": 0, "error": "DOM changed"}
    )
    summary["health_matrix"].append(
        {"source_id": "hrtagold", "status": "ANOMALY_QUARANTINED", "valid_count": 0, "quarantined_count": 20, "error": "Spike"}
    )
    alerts = evaluate_alerts(summary)
    assert [a["source_id"] for a in alerts] == ["anekalogam", "hrtagold"]

    md = format_alert_markdown("2026-12-16", alerts)
    assert "anekalogam" in md
    assert "hrtagold" in md

    posted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        posted.append(str(request.url))
        return httpx.Response(200, json={"ok": True})

    sent = dispatch_webhook_alerts(
        md,
        webhook_url="https://hooks.example.test/services/123",
        telegram_token="tok123",
        telegram_chat_id="999",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert sent == ["webhook", "telegram"]
    assert len(posted) == 2
