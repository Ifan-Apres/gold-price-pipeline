from datetime import datetime, timezone
import json
from pathlib import Path

import httpx

from src.core.config import PipelineSettings
from src.core.models import Granularity, ProductType, ScrapeStatus
from src.sources.treasury import TreasuryScraper
import src.sources.treasury.scraper as treasury_scraper_mod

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


def test_treasury_clamps_end_date_to_utc_during_early_morning_wib(monkeypatch):
    """Simulate 2026-12-16T18:31:25Z == 2026-12-17 01:31:25 WIB (issue #1 scenario)."""
    daily_json = json.loads((FIXTURES / "daily.json").read_text(encoding="utf-8"))
    fake_now = datetime(2026, 12, 16, 18, 31, 25, tzinfo=timezone.utc)
    monkeypatch.setattr(treasury_scraper_mod, "now_utc", lambda: fake_now)
    monkeypatch.setattr(treasury_scraper_mod, "today_jakarta_str", lambda: "2026-12-17")

    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_payloads.append(body)
        if body["end_date"] > "2026-12-16":
            return httpx.Response(
                400,
                json={"errors": [{"status": "400", "code": "Bad Request", "detail": "end_date cannot exceed time now"}]},
            )
        return httpx.Response(200, json=daily_json)

    scraper = TreasuryScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-17")
    assert res.status == ScrapeStatus.OK
    assert seen_payloads[0]["end_date"] == "2026-12-16"
    assert res.records[0].price_date == "2026-12-17"


def test_treasury_400_exceed_now_fallback_retries_previous_day(monkeypatch):
    """If upstream clock skew still rejects utc_today with HTTP 400, fallback cleanly to utc_today - 1."""
    daily_json = json.loads((FIXTURES / "daily.json").read_text(encoding="utf-8"))
    fake_now = datetime(2026, 12, 17, 0, 0, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(treasury_scraper_mod, "now_utc", lambda: fake_now)
    monkeypatch.setattr(treasury_scraper_mod, "today_jakarta_str", lambda: "2026-12-17")

    seen_end_dates: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_end_dates.append(body["end_date"])
        if body["end_date"] == "2026-12-17":
            return httpx.Response(
                400,
                json={"errors": [{"status": "400", "code": "Bad Request", "detail": "end_date cannot exceed time now"}]},
            )
        return httpx.Response(200, json=daily_json)

    scraper = TreasuryScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-17")
    assert res.status == ScrapeStatus.OK
    assert seen_end_dates == ["2026-12-17", "2026-12-16"]
