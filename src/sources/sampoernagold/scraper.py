from typing import Any

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings
from src.core.models import FetchStrategy, RawPriceRecord
from src.sources.sampoernagold.parser import (
    parse_sampoernagold_chart_backfill,
    parse_sampoernagold_html,
)


class SampoernaGoldScraper(BaseScraper):
    HOME_URL = "https://sampoernagold.com/"
    CHART_URL = "https://sampoernagold.com/ajax/chart_daily_price?interval=all"
    supports_backfill = True

    def __init__(
        self,
        *,
        settings: PipelineSettings | None = None,
        client: httpx.Client | None = None,
        retry_wait_multiplier: float = 1.0,
        polite_delay_seconds: float | None = None,
    ) -> None:
        super().__init__(
            "sampoernagold",
            FetchStrategy.HTML_SEMANTIC,
            settings=settings,
            client=client,
            retry_wait_multiplier=retry_wait_multiplier,
            polite_delay_seconds=polite_delay_seconds,
        )

    def fetch_daily(self) -> str:
        return self.get(self.HOME_URL).text

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        return parse_sampoernagold_html(str(raw_payload), price_date)

    def fetch_backfill(self, start_date: str, end_date: str) -> list[list[Any]]:
        resp = self.get(
            self.CHART_URL,
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": self.HOME_URL,
                "Accept": "application/json",
            },
        )
        return resp.json()

    def parse_backfill(self, raw_payload: Any, start_date: str, end_date: str) -> list[RawPriceRecord]:
        return parse_sampoernagold_chart_backfill(raw_payload, start_date, end_date)
