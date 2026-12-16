from typing import Any

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings
from src.core.models import FetchStrategy, RawPriceRecord
from src.sources.hrtagold.parser import parse_hrtagold_daily


class HrtaGoldScraper(BaseScraper):
    API_URL = "https://hrtagold.id/api/v1/brandings/price/daily"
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
            "hrtagold",
            FetchStrategy.JSON_API,
            settings=settings,
            client=client,
            retry_wait_multiplier=retry_wait_multiplier,
            polite_delay_seconds=polite_delay_seconds,
        )

    def fetch_daily(self) -> dict[str, Any]:
        resp = self.get(self.API_URL, headers={"Accept": "application/json"})
        return resp.json()

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        return parse_hrtagold_daily(raw_payload, price_date)
