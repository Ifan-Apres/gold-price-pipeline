from typing import Any

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings
from src.core.models import FetchStrategy, RawPriceRecord
from src.sources.indogold.parser import INDOGOLD_PRODUCT_BRANDS, parse_indogold_table


class IndoGoldScraper(BaseScraper):
    PAGE_URL = "https://www.indogold.id/harga-emas-hari-ini"
    TABLE_URL = "https://www.indogold.id/harga-emas-hari-ini/tabel"
    supports_backfill = False

    def __init__(
        self,
        *,
        settings: PipelineSettings | None = None,
        client: httpx.Client | None = None,
        retry_wait_multiplier: float = 1.0,
        polite_delay_seconds: float | None = None,
    ) -> None:
        super().__init__(
            "indogold",
            FetchStrategy.JSON_API,
            settings=settings,
            client=client,
            retry_wait_multiplier=retry_wait_multiplier,
            polite_delay_seconds=polite_delay_seconds,
        )

    def fetch_daily(self) -> dict[str, dict[str, Any]]:
        token, _ = self.fetch_csrf_from_meta(self.PAGE_URL)
        results: dict[str, dict[str, Any]] = {}
        for product_code in INDOGOLD_PRODUCT_BRANDS:
            resp = self.post_with_csrf(
                self.TABLE_URL,
                token,
                json_body={"product": product_code},
                referer=self.PAGE_URL,
            )
            results[product_code] = resp.json()
        return results

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        records: list[RawPriceRecord] = []
        for product_code, payload in raw_payload.items():
            records.extend(parse_indogold_table(product_code, payload, price_date))
        return records
