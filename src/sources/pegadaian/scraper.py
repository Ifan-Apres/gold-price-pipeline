from typing import Any

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings
from src.core.models import FetchStrategy, RawPriceRecord
from src.sources.pegadaian.parser import parse_pegadaian_chart_backfill, parse_pegadaian_daily


class PegadaianScraper(BaseScraper):
    PRICES_URL = "https://pegadaian.co.id/gold/prices"
    TABLE_URL = "https://pegadaian.co.id/gold/prices/table"
    CHART_URL = "https://pegadaian.co.id/gold/prices/chart"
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
            "pegadaian",
            FetchStrategy.JSON_API,
            settings=settings,
            client=client,
            retry_wait_multiplier=retry_wait_multiplier,
            polite_delay_seconds=polite_delay_seconds,
        )

    def fetch_daily(self) -> dict[str, Any]:
        prices_resp = self.get(self.PRICES_URL, headers={"Accept": "application/json"})
        table_resp = self.get(self.TABLE_URL, headers={"Accept": "application/json"})
        return {
            "prices": prices_resp.json(),
            "table": table_resp.json(),
        }

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        return parse_pegadaian_daily(
            raw_payload["prices"],
            raw_payload["table"],
            price_date,
        )

    def fetch_backfill(self, start_date: str, end_date: str) -> dict[str, Any]:
        resp = self.get(self.CHART_URL, headers={"Accept": "application/json"})
        return resp.json()

    def parse_backfill(self, raw_payload: Any, start_date: str, end_date: str) -> list[RawPriceRecord]:
        return parse_pegadaian_chart_backfill(raw_payload, start_date, end_date)
