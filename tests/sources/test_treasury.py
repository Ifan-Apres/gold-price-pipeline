import json
from pathlib import Path

import httpx

from src.core.config import PipelineSettings
from src.core.models import Granularity, ProductType, ScrapeStatus
from src.sources.treasury import TreasuryScraper

FIXTURES = Path("tests/fixtures/treasury")


def test_treasury_daily_and_backfill():
    daily_json = json.loads((FIXTURES / "daily.json").read_text(encoding="utf-8"))
    hist_json = json.loads((FIXTURES / "history_sample.json").read_text(encoding="utf-8"))

    def handler_daily(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=daily_json)

    scraper = TreasuryScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler_daily)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    assert len(res.records) == 1
    rec = res.records[0]
    assert rec.product_type == ProductType.DIGITAL_GOLD
    assert rec.customer_buy_price_idr > rec.customer_buyback_price_idr

    def handler_hist(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=hist_json)

    scraper_hist = TreasuryScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler_hist)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res_bf = scraper_hist.run_backfill(start_date="2026-11-01", end_date="2026-12-16")
    assert res_bf.status == ScrapeStatus.OK
    assert len(res_bf.records) > 30
    assert all(r.granularity == Granularity.DAILY for r in res_bf.records)
