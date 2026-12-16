from typing import Any

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings
from src.core.models import FetchStrategy, RawPriceRecord, ScrapeResult
from src.core.validation import ValidationEngine
from src.sources.anekalogam.parser import parse_anekalogam_backfill, parse_anekalogam_html


class AnekaLogamScraper(BaseScraper):
    HOME_URL = "https://www.anekalogam.co.id/id"
    CHART_URL = "https://www.anekalogam.co.id/getgoldrate"
    CSRF_REGEX = r'getgoldrate\?_token=(?:"\s*\+\s*")?([A-Za-z0-9]+)&type='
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
            "anekalogam",
            FetchStrategy.HTML_SEMANTIC,
            settings=settings,
            client=client,
            retry_wait_multiplier=retry_wait_multiplier,
            polite_delay_seconds=polite_delay_seconds,
        )

    def fetch_daily(self) -> str:
        return self.get(self.HOME_URL).text

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        return parse_anekalogam_html(str(raw_payload), price_date)

    def fetch_backfill(self, start_date: str, end_date: str) -> list[list[Any]]:
        token, _ = self.fetch_csrf_from_regex(self.HOME_URL, self.CSRF_REGEX)
        resp = self.get(
            f"{self.CHART_URL}?_token={token}&type=lmbaru",
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": self.HOME_URL,
                "Accept": "application/json",
            },
        )
        return resp.json()

    def parse_backfill(self, raw_payload: Any, start_date: str, end_date: str) -> list[RawPriceRecord]:
        return parse_anekalogam_backfill(raw_payload, start_date, end_date)

    def run_backfill(
        self,
        *,
        start_date: str,
        end_date: str,
        validator: ValidationEngine | None = None,
    ) -> ScrapeResult:
        res = super().run_backfill(start_date=start_date, end_date=end_date, validator=validator)
        if res.records:
            dates = sorted(r.price_date for r in res.records)
            meta = dict(res.metadata)
            meta.update(
                {
                    "actual_min_date": dates[0],
                    "actual_max_date": dates[-1],
                    "interpolation": "none",
                    "gap_note": (
                        f"Upstream /getgoldrate series ends at {dates[-1]} "
                        f"(post-June 2026 gap preserved without interpolation)."
                        if dates[-1] < end_date
                        else "Complete through requested end_date."
                    ),
                }
            )
            res = res.model_copy(update={"metadata": meta})
        return res
