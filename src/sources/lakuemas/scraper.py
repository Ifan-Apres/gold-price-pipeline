from typing import Any

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings
from src.core.models import FetchStrategy, RawPriceRecord
from src.sources.lakuemas.parser import parse_lakuemas_backfill, parse_lakuemas_body_html


class LakuemasScraper(BaseScraper):
    PAGE_URL = "https://lakuemas.com/harga"
    BUY_API_URL = "https://lakuemas.com/api/get_buy"
    SELL_API_URL = "https://lakuemas.com/api/get_sell"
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
            "lakuemas",
            FetchStrategy.HTML_SEMANTIC,
            settings=settings,
            client=client,
            retry_wait_multiplier=retry_wait_multiplier,
            polite_delay_seconds=polite_delay_seconds,
        )

    def fetch_daily(self) -> str:
        return self.get(self.PAGE_URL).text

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        return parse_lakuemas_body_html(str(raw_payload), price_date)

    def fetch_backfill(self, start_date: str, end_date: str) -> dict[str, Any]:
        token, _ = self.fetch_csrf_from_meta(self.PAGE_URL)
        buy_1m = self.post_with_csrf(
            self.BUY_API_URL,
            token,
            form_data={"range": "1 month", "buy": "buy"},
            referer=self.PAGE_URL,
        ).json()
        sell_1m = self.post_with_csrf(
            self.SELL_API_URL,
            token,
            form_data={"range": "1 month", "sell": "sell"},
            referer=self.PAGE_URL,
        ).json()
        buy_1y = self.post_with_csrf(
            self.BUY_API_URL,
            token,
            form_data={"range": "1 year", "buy": "buy"},
            referer=self.PAGE_URL,
        ).json()
        sell_1y = self.post_with_csrf(
            self.SELL_API_URL,
            token,
            form_data={"range": "1 year", "sell": "sell"},
            referer=self.PAGE_URL,
        ).json()
        return {
            "buy_1m": buy_1m,
            "sell_1m": sell_1m,
            "buy_1y": buy_1y,
            "sell_1y": sell_1y,
        }

    def parse_backfill(self, raw_payload: Any, start_date: str, end_date: str) -> list[RawPriceRecord]:
        return parse_lakuemas_backfill(raw_payload, start_date, end_date)
