import json
from pathlib import Path

import httpx

from src.core.config import PipelineSettings
from src.core.models import Granularity, ScrapeStatus
from src.sources.sampoernagold import SampoernaGoldScraper

FIXTURES = Path("tests/fixtures/sampoernagold")


def test_sampoernagold_daily_semantic_and_reordered_columns():
    html = (FIXTURES / "home.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    scraper = SampoernaGoldScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    assert len(res.records) == 8
    r1g = next(r for r in res.records if r.weight_gram == 1.0)
    assert r1g.customer_buy_price_idr > r1g.customer_buyback_price_idr

    # Verify resilience when table columns are reordered (Buyback before Jual)
    reordered_html = """
    <html><body><table>
      <tr><th>Harga Buyback (Rp)</th><th>Emas (gr)</th><th>Harga Jual (Rp)</th></tr>
      <tr><td>Rp 2.306.000</td><td>1</td><td>Rp 2.401.000</td></tr>
    </table></body></html>
    """
    scraper_reordered = SampoernaGoldScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=reordered_html))),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res2 = scraper_reordered.run_daily(price_date="2026-12-16")
    assert res2.status == ScrapeStatus.OK
    assert res2.records[0].customer_buy_price_idr == 2401000
    assert res2.records[0].customer_buyback_price_idr == 2306000


def test_sampoernagold_backfill_sell_only():
    chart = json.loads((FIXTURES / "chart_all.json").read_text(encoding="utf-8"))
    scraper = SampoernaGoldScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=chart))),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_backfill(start_date="2024-01-01", end_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    assert len(res.records) > 1000
    assert min(r.price_date for r in res.records) == "2024-01-16"
    assert all(
        r.customer_buyback_price_idr is None and r.spread_idr is None and r.granularity == Granularity.DAILY
        for r in res.records
    )
