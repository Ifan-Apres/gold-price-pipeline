import json
import re

from src.core.models import (
    FetchStrategy,
    GoldPriceRecord,
    Granularity,
    ProductType,
    ScrapeResult,
    ScrapeStatus,
)
from src.core.storage import StorageManager
from src.reporting.dashboard import DashboardGenerator
from src.reporting.summary import SummaryGenerator


def _rec(
    *,
    price_date: str,
    source_id: str,
    product_type: ProductType,
    brand: str,
    series: str,
    weight_gram: float,
    buy: int | None,
    buyback: int | None,
    raw_label: str | None = None,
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
        raw_label=raw_label or f"{source_id} {brand} {series} {weight_gram}g",
        fetch_strategy=FetchStrategy.JSON_API,
    )


def test_dashboard_generator_builds_standalone_html_and_escapes_script_tags(tmp_path):
    storage = StorageManager(
        sqlite_path=tmp_path / "gold.db",
        parquet_path=tmp_path / "gold.parquet",
        csv_path=tmp_path / "gold.csv",
        quarantine_dir=tmp_path / "quarantine",
    )

    records = [
        _rec(
            price_date="2024-01-16",
            source_id="treasury",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="REGULER",
            weight_gram=1.0,
            buy=1100000,
            buyback=1060000,
        ),
        _rec(
            price_date="2026-06-19",
            source_id="anekalogam",
            product_type=ProductType.PHYSICAL_BAR,
            brand="ANTAM",
            series="LM_BARU",
            weight_gram=1.0,
            buy=2602000,
            buyback=None,
        ),
        _rec(
            price_date="2026-12-16",
            source_id="treasury",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="REGULER",
            weight_gram=1.0,
            buy=2217197,
            buyback=2144097,
        ),
        _rec(
            price_date="2026-12-16",
            source_id="pegadaian",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="TABUNGAN_EMAS",
            weight_gram=0.01,
            buy=22570,
            buyback=21890,
        ),
        _rec(
            price_date="2026-12-16",
            source_id="sampoernagold",
            product_type=ProductType.PHYSICAL_BAR,
            brand="SAMPOERNA_GOLD",
            series="REGULER",
            weight_gram=1.0,
            buy=2401000,
            buyback=2306000,
        ),
        _rec(
            price_date="2026-12-16",
            source_id="galeri24",
            product_type=ProductType.PHYSICAL_BAR,
            brand="ANTAM",
            series="REGULER",
            weight_gram=1.0,
            buy=2509000,
            buyback=2175000,
            raw_label="Test </script><script>alert(1)</script> label",
        ),
    ]
    storage.upsert_records(records)
    parquet_path, _ = storage.export_clean_datasets()

    results = [
        ScrapeResult(
            source_id="treasury",
            status=ScrapeStatus.OK,
            price_date="2026-12-16",
            executed_at_utc="2026-12-16T03:00:00Z",
            fetch_strategy=FetchStrategy.JSON_API,
            records=[records[2]],
        ),
        ScrapeResult(
            source_id="logammulia",
            status=ScrapeStatus.DISABLED_WAF_BLOCKED,
            price_date="2026-12-16",
            executed_at_utc="2026-12-16T03:00:00Z",
            error="Akamai 403",
        ),
    ]

    summary = SummaryGenerator().generate(
        price_date="2026-12-16",
        results=results,
        storage=storage,
        reports_dir=tmp_path / "reports",
        write_files=False,
    )
    out_html = DashboardGenerator().generate(
        summary=summary,
        parquet_path=parquet_path,
        output_path=tmp_path / "reports" / "index.html",
    )

    assert out_html.exists()
    html = out_html.read_text(encoding="utf-8")

    # Ensure Plotly CDN & all 4 visual containers exist
    assert "https://cdn.plot.ly/plotly-" in html
    for dom_id in ("chart-history", "chart-competitor-prices", "chart-competitor-spread", "chart-brands", "all-rows-table", "health-matrix-table"):
        assert f'id="{dom_id}"' in html

    # Ensure </script> inside raw_label was safely escaped and never closed the JSON tag prematurely
    assert "</script><script>alert(1)</script>" not in html
    m = re.search(r'<script id="dashboard-data" type="application/json">(.*?)</script>', html, re.S)
    assert m is not None
    embedded = json.loads(m.group(1))

    assert embedded["meta"]["price_date"] == "2026-12-16"
    assert embedded["historical"]["treasury"]["dates"] == ["2024-01-16", "2026-12-16"]
    assert embedded["historical"]["anekalogam"]["dates"] == ["2026-06-19"]
    assert embedded["historical"]["pegadaian"]["buy"] == [2257000.0]

    peg_row = next(r for r in embedded["daily_rows"] if r["source_id"] == "pegadaian")
    assert peg_row["spread_per_gram_idr"] == 68000.0
