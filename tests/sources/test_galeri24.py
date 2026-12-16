from pathlib import Path

import httpx

from src.core.config import PipelineSettings
from src.core.models import ProductType, ScrapeStatus
from src.sources.galeri24 import Galeri24Scraper
from src.sources.galeri24.parser import GALERI24_CATEGORY_MAP

FIXTURE = Path("tests/fixtures/galeri24/harga_emas.html")


def test_galeri24_decodes_nuxt_and_covers_all_19_categories():
    html = FIXTURE.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    scraper = Galeri24Scraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    assert len(res.records) == 111
    assert res.quarantined == []

    expected_pairs = {(brand, series) for _, brand, series in GALERI24_CATEGORY_MAP.values()}
    actual_pairs = {(r.brand, r.series) for r in res.records}
    assert expected_pairs.issubset(actual_pairs)

    dinar = [r for r in res.records if r.series == "DINAR_G24"]
    assert all(r.product_type == ProductType.COIN_DINAR for r in dinar)

    sentra = [r for r in res.records if r.series == "SENTRA_BUYBACK"]
    assert all(r.customer_buy_price_idr is None and r.customer_buyback_price_idr > 0 for r in sentra)

    batik_series = [r for r in res.records if r.series == "BATIK_SERIES"]
    assert any(r.customer_buyback_price_idr is None for r in batik_series)

    ubs_disney = [r for r in res.records if r.series == "DISNEY"]
    assert any(r.customer_buyback_price_idr is None for r in ubs_disney)

    baby_tumbuhan = [r for r in res.records if r.series == "BABY_SERIES_TUMBUHAN"]
    assert all(r.customer_buy_price_idr > 0 and r.customer_buyback_price_idr is None for r in baby_tumbuhan)
