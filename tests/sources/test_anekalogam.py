import json
from pathlib import Path

import httpx

from src.core.config import PipelineSettings
from src.core.models import Granularity, ScrapeStatus
from src.sources.anekalogam import AnekaLogamScraper

FIXTURES = Path("tests/fixtures/anekalogam")


def test_anekalogam_daily_ignores_fx_table_and_parses_spot_plus_certicard():
    html = (FIXTURES / "home.html").read_text(encoding="utf-8")
    scraper = AnekaLogamScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=html))),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    spot = [r for r in res.records if r.series == "SPOT_100G_PER_GRAM"]
    certi = [r for r in res.records if r.series == "CERTICARD"]
    assert len(spot) == 1
    assert len(certi) == 12
    assert all(r.brand == "ANTAM" and r.source_id == "anekalogam" for r in res.records)
    assert all((r.customer_buy_price_idr or r.customer_buyback_price_idr) > 100000 for r in res.records)
    assert any(r.weight_gram == 1000.0 and r.customer_buyback_price_idr == 2165000000 for r in certi)


def test_anekalogam_backfill_preserves_stale_gap_without_interpolation():
    html = (FIXTURES / "home.html").read_text(encoding="utf-8")
    chart = json.loads((FIXTURES / "getgoldrate.json").read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/id":
            return httpx.Response(200, text=html)
        if request.url.path == "/getgoldrate":
            return httpx.Response(200, json=chart)
        return httpx.Response(404)

    scraper = AnekaLogamScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_backfill(start_date="2024-01-01", end_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    assert len(res.records) == 696
    assert res.metadata["actual_min_date"] == "2024-01-03"
    assert res.metadata["actual_max_date"] == "2026-06-19"
    assert res.metadata["interpolation"] == "none"
    assert all(r.granularity == Granularity.DAILY for r in res.records)
