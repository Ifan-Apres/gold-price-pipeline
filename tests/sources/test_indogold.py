import json
from pathlib import Path

import httpx

from src.core.config import PipelineSettings
from src.core.models import ScrapeStatus
from src.sources.indogold import IndoGoldScraper

FIXTURES = Path("tests/fixtures/indogold")


def test_indogold_csrf_flow_and_three_brands():
    fixtures_by_prod = {
        prod: json.loads((FIXTURES / f"{prod}.json").read_text(encoding="utf-8"))
        for prod in ("IDG_33", "LM_1", "UBS_5")
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/harga-emas-hari-ini":
            return httpx.Response(
                200,
                text='<html><head><meta name="csrf-token" content="ig-tok-1"></head></html>',
                headers={"Set-Cookie": "ig_sess=ok; Path=/"},
            )
        if request.method == "POST" and request.url.path == "/harga-emas-hari-ini/tabel":
            assert request.headers.get("x-csrf-token") == "ig-tok-1"
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(200, json=fixtures_by_prod[body["product"]])
        return httpx.Response(404)

    scraper = IndoGoldScraper(
        settings=PipelineSettings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry_wait_multiplier=0.0,
        polite_delay_seconds=0.0,
    )
    res = scraper.run_daily(price_date="2026-12-16")
    assert res.status == ScrapeStatus.OK
    assert {"INDOGOLD", "ANTAM", "UBS"} == {r.brand for r in res.records}
    antam_variants = {r.series for r in res.records if r.brand == "ANTAM"}
    assert {"TAHUN_2026", "TAHUN_2025", "TAHUN_2024"}.issubset(antam_variants)
    assert all(r.source_id == "indogold" for r in res.records)
