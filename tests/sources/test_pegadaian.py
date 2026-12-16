import json
from pathlib import Path

import httpx
import pytest

from src.core.config import PipelineSettings
from src.core.models import Granularity, ProductType, ScrapeStatus
from src.sources.pegadaian import PegadaianScraper

FIXTURES = Path("tests/fixtures/pegadaian")


def test_pegadaian_daily_scaling_and_vendors():
    prices_json = json.loads((FIXTURES / "prices.json").read_text(encoding="utf-8"))
    table_json = json.loads((FIXTURES / "table.json").read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/gold/prices":
            return httpx.Response(200, json=prices_json)
        if request.url.path == "/gold/prices/table":
            return httpx.Response(200, json=table_json)
        return httpx.Response(404)

    scraper = PegadaianScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-16")
    assert res.status == ScrapeStatus.OK

    spot = next(r for r in res.records if r.product_type == ProductType.DIGITAL_GOLD)
    assert spot.weight_gram == 0.01
    assert spot.price_per_gram_buy_idr == pytest.approx(spot.customer_buy_price_idr * 100.0)
    assert spot.price_per_gram_buyback_idr == pytest.approx(spot.customer_buyback_price_idr * 100.0)
    assert spot.customer_buy_price_idr >= spot.customer_buyback_price_idr

    bars = [r for r in res.records if r.product_type == ProductType.PHYSICAL_BAR]
    assert len(bars) > 20
    assert {"ANTAM", "GALERI_24", "UBS", "LOTUS_ARCHI"}.issubset({b.brand for b in bars})
    assert all(b.source_id == "pegadaian" for b in bars)


def test_pegadaian_chart_backfill():
    chart_json = json.loads((FIXTURES / "chart.json").read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chart_json)

    scraper = PegadaianScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_backfill(start_date="2025-12-21", end_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    assert len(res.records) >= 350
    assert all(r.granularity == Granularity.DAILY for r in res.records)
    assert all(r.weight_gram == 0.01 for r in res.records)
