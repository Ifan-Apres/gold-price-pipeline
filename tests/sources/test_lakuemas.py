import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx

from src.core.config import PipelineSettings
from src.core.models import Granularity, ScrapeStatus
from src.sources.lakuemas import LakuemasScraper

FIXTURES = Path("tests/fixtures/lakuemas")


def test_lakuemas_body_ignores_inverted_meta():
    html = (FIXTURES / "harga.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    scraper = LakuemasScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    assert len(res.records) == 1
    rec = res.records[0]
    assert rec.customer_buy_price_idr == 2226000
    assert rec.customer_buyback_price_idr == 2153000
    assert rec.customer_buy_price_idr >= rec.customer_buyback_price_idr


def test_lakuemas_backfill_1m_daily_dedup_and_1y_monthly():
    html = (FIXTURES / "harga.html").read_text(encoding="utf-8")
    buy_1m = json.loads((FIXTURES / "get_buy_1m.json").read_text(encoding="utf-8"))
    sell_1m = json.loads((FIXTURES / "get_sell_1m.json").read_text(encoding="utf-8"))
    buy_1y = json.loads((FIXTURES / "get_buy_1y.json").read_text(encoding="utf-8"))
    sell_1y = json.loads((FIXTURES / "get_sell_1y.json").read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, text=html)
        form = parse_qs(request.content.decode("utf-8"))
        rng = form.get("range", [""])[0]
        if request.url.path == "/api/get_buy":
            return httpx.Response(200, json=buy_1m if rng == "1 month" else buy_1y)
        if request.url.path == "/api/get_sell":
            return httpx.Response(200, json=sell_1m if rng == "1 month" else sell_1y)
        return httpx.Response(404)

    scraper = LakuemasScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_backfill(start_date="2026-01-01", end_date="2026-12-16")
    assert res.status == ScrapeStatus.OK

    daily = [r for r in res.records if r.granularity == Granularity.DAILY]
    monthly = [r for r in res.records if r.granularity == Granularity.MONTHLY]
    assert len(daily) > 20
    assert len(monthly) == 12
    # Last intraday observation on 2026-12-16 must match buy=2226000, buyback=2153000
    dec16 = next(r for r in daily if r.price_date == "2026-12-16")
    assert dec16.customer_buy_price_idr == 2226000
    assert dec16.customer_buyback_price_idr == 2153000
