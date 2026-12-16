from typing import Any

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings
from src.core.models import FetchStrategy, RawPriceRecord
from src.sources.galeri24.parser import parse_galeri24_html


class Galeri24Scraper(BaseScraper):
    URL = "https://galeri24.co.id/harga-emas"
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
            "galeri24",
            FetchStrategy.JSON_API,
            settings=settings,
            client=client,
            retry_wait_multiplier=retry_wait_multiplier,
            polite_delay_seconds=polite_delay_seconds,
        )

    def fetch_daily(self) -> str:
        return self.get(self.URL).text

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        return parse_galeri24_html(str(raw_payload), price_date)
