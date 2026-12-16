import json

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings, now_utc_iso
from src.core.models import FetchStrategy, ProductType, RawPriceRecord, ScrapeStatus


class _CsrfTestScraper(BaseScraper):
    def __init__(self, *, client: httpx.Client, settings: PipelineSettings) -> None:
        super().__init__(
            "indogold_test",
            FetchStrategy.JSON_API,
            settings=settings,
            client=client,
            retry_wait_multiplier=0.0,
            polite_delay_seconds=0.0,
        )

    def fetch_daily(self):
        token, _ = self.fetch_csrf_from_meta("https://example.test/page")
        resp = self.post_with_csrf(
            "https://example.test/api/tabel",
            token,
            json_body={"product": "LM_1"},
            referer="https://example.test/page",
        )
        return resp.json()

    def parse_daily(self, raw_payload, price_date: str) -> list[RawPriceRecord]:
        return [
            RawPriceRecord(
                price_date=price_date,
                scraped_at_utc=now_utc_iso(),
                source_id=self.source_id,
                product_type=ProductType.PHYSICAL_BAR,
                brand="ANTAM",
                series="REGULER",
                weight_gram=1.0,
                customer_buy_price_idr=raw_payload["buy"],
                customer_buyback_price_idr=raw_payload["buyback"],
                raw_label="Mock Antam 1g",
                fetch_strategy=self.fetch_strategy,
            )
        ]


class _EmptyParseScraper(BaseScraper):
    def fetch_daily(self):
        return {"rows": []}

    def parse_daily(self, raw_payload, price_date: str) -> list[RawPriceRecord]:
        return []


class _CrashingParseScraper(BaseScraper):
    def fetch_daily(self):
        return "<html>broken</html>"

    def parse_daily(self, raw_payload, price_date: str) -> list[RawPriceRecord]:
        raise ValueError("Header column changed")


def test_csrf_meta_cookie_propagation_and_post():
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/page":
            return httpx.Response(
                200,
                text='<html><head><meta name="csrf-token" content="secret-csrf-123"></head></html>',
                headers={"Set-Cookie": "laravel_session=abc999; Path=/"},
            )
        if request.method == "POST" and request.url.path == "/api/tabel":
            seen_headers.update({k.lower(): v for k, v in request.headers.items()})
            return httpx.Response(200, json={"buy": 2484000, "buyback": 2240000})
        return httpx.Response(404)

    settings = PipelineSettings(http_max_retries=2)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    scraper = _CsrfTestScraper(client=client, settings=settings)

    result = scraper.run_daily(price_date="2026-12-16")
    assert result.status == ScrapeStatus.OK
    assert len(result.records) == 1
    assert result.records[0].customer_buy_price_idr == 2484000
    assert seen_headers.get("x-csrf-token") == "secret-csrf-123"
    assert "laravel_session=abc999" in seen_headers.get("cookie", "")


def test_csrf_from_regex_extraction():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text='<script>var url = "https://www.anekalogam.co.id/getgoldrate?_token=" + "tokXYZ987&type=lmbaru";</script>',
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    scraper = _EmptyParseScraper("anekalogam", FetchStrategy.HTML_SEMANTIC, client=client, retry_wait_multiplier=0.0, polite_delay_seconds=0.0)
    token, _ = scraper.fetch_csrf_from_regex("https://www.anekalogam.co.id/id", r'getgoldrate\?_token="\s*\+\s*"([A-Za-z0-9]+)&type=')
    assert token == "tokXYZ987"


def test_retry_on_503_and_429_but_fail_fast_on_403():
    attempts = {"count": 0}

    def retry_handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(503, text="Service Unavailable")
        if attempts["count"] == 2:
            return httpx.Response(429, text="Too Many Requests")
        return httpx.Response(200, json={"ok": True})

    settings = PipelineSettings(http_max_retries=3)
    client = httpx.Client(transport=httpx.MockTransport(retry_handler))
    scraper = _EmptyParseScraper("test_retry", FetchStrategy.JSON_API, settings=settings, client=client, retry_wait_multiplier=0.0, polite_delay_seconds=0.0)
    resp = scraper.get("https://example.test/data")
    assert resp.status_code == 200
    assert attempts["count"] == 3

    waf_attempts = {"count": 0}

    def waf_handler(request: httpx.Request) -> httpx.Response:
        waf_attempts["count"] += 1
        return httpx.Response(403, text="Access Denied")

    client_waf = httpx.Client(transport=httpx.MockTransport(waf_handler))
    scraper_waf = _CsrfTestScraper(client=client_waf, settings=settings)
    res_waf = scraper_waf.run_daily(price_date="2026-12-16")
    assert res_waf.status == ScrapeStatus.FAILED
    assert waf_attempts["count"] == 1
    assert "403" in (res_waf.error or "")


def test_zero_silent_failure_and_snapshot_preservation():
    empty_scraper = _EmptyParseScraper("empty_src", FetchStrategy.JSON_API, retry_wait_multiplier=0.0, polite_delay_seconds=0.0)
    res_empty = empty_scraper.run_daily(price_date="2026-12-16")
    assert res_empty.status == ScrapeStatus.FAILED
    assert "Zero records parsed" in (res_empty.error or "")
    assert res_empty.raw_snapshot_on_failure == {"rows": []}

    crash_scraper = _CrashingParseScraper("crash_src", FetchStrategy.HTML_SEMANTIC, retry_wait_multiplier=0.0, polite_delay_seconds=0.0)
    res_crash = crash_scraper.run_daily(price_date="2026-12-16")
    assert res_crash.status == ScrapeStatus.FAILED
    assert "Header column changed" in (res_crash.error or "")
    assert res_crash.raw_snapshot_on_failure == "<html>broken</html>"
