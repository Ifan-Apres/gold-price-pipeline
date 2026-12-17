from datetime import date, timedelta
from typing import Any

import httpx

from src.core.base_scraper import BaseScraper, NonRetryableHttpError
from src.core.config import PipelineSettings, now_utc, today_jakarta_str
from src.core.models import FetchStrategy, RawPriceRecord
from src.sources.treasury.parser import parse_treasury_backfill, parse_treasury_daily


class TreasuryScraper(BaseScraper):
    API_URL = "https://webv2-api.treasury.id/api/v1/external/wp/gold/price"
    REQUEST_HEADERS = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Origin": "https://www.treasury.id",
        "Referer": "https://www.treasury.id/",
    }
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
            "treasury",
            FetchStrategy.JSON_API,
            settings=settings,
            client=client,
            retry_wait_multiplier=retry_wait_multiplier,
            polite_delay_seconds=polite_delay_seconds,
        )

    def _post_range(self, start_date: str, end_date: str) -> dict[str, Any]:
        payload = {
            "start_date": start_date,
            "end_date": end_date,
            "type": "last_price",
            "region": "id",
            "assetType": "gold",
        }
        resp = self.post(self.API_URL, json=payload, headers=self.REQUEST_HEADERS)
        return resp.json()

    def _query_range(self, start_date: str, end_date: str) -> dict[str, Any]:
        try:
            return self._post_range(start_date, end_date)
        except NonRetryableHttpError as exc:
            if exc.status_code == 400 and "end_date cannot exceed time now" in str(exc):
                fallback_end = (date.fromisoformat(end_date) - timedelta(days=1)).isoformat()
                fallback_start = min(start_date, fallback_end)
                self.logger.warning(
                    "Treasury end_date exceeded upstream UTC clock; retrying with previous UTC day",
                    extra={"event": "treasury_utc_fallback", "url": self.API_URL},
                )
                return self._post_range(fallback_start, fallback_end)
            raise

    @staticmethod
    def _max_safe_utc_date() -> date:
        return now_utc().date()

    def fetch_daily(self) -> dict[str, Any]:
        wib_today = date.fromisoformat(today_jakarta_str())
        end_d = min(wib_today, self._max_safe_utc_date())
        start_d = end_d - timedelta(days=7)
        return self._query_range(start_d.isoformat(), end_d.isoformat())

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        return parse_treasury_daily(raw_payload, price_date)

    def fetch_backfill(self, start_date: str, end_date: str) -> dict[str, Any]:
        safe_end = min(date.fromisoformat(end_date), self._max_safe_utc_date())
        safe_start = min(date.fromisoformat(start_date), safe_end)
        return self._query_range(safe_start.isoformat(), safe_end.isoformat())

    def parse_backfill(self, raw_payload: Any, start_date: str, end_date: str) -> list[RawPriceRecord]:
        return parse_treasury_backfill(raw_payload, start_date, end_date)
