import json
from pathlib import Path

import httpx

from src.core.config import PipelineSettings
from src.core.models import ScrapeStatus
from src.sources.hrtagold import HrtaGoldScraper

FIXTURE = Path("tests/fixtures/hrtagold/daily.json")


def test_hrtagold_daily_gold_and_prime_series():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    scraper = HrtaGoldScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    gold_rows = [r for r in res.records if r.series == "GOLD"]
    prime_rows = [r for r in res.records if r.series == "PRIME"]
    assert len(gold_rows) == 17
    assert len(prime_rows) == 3
    assert all(r.brand == "HRTA" and r.customer_buy_price_idr >= r.customer_buyback_price_idr for r in res.records)
