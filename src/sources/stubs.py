from typing import Any

import httpx

from src.core.base_scraper import BaseScraper
from src.core.config import PipelineSettings, now_utc_iso, today_jakarta_str
from src.core.models import FetchStrategy, RawPriceRecord, ScrapeResult, ScrapeStatus
from src.core.validation import ValidationEngine


class DisabledSourceAdapter(BaseScraper):
    """Non-network stub adapter for WAF-blocked or origin-down sources (no bypass attempted)."""

    supports_backfill: bool = False

    def __init__(
        self,
        source_id: str,
        *,
        disabled_status: ScrapeStatus,
        reason: str,
        target_url: str,
        settings: PipelineSettings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        super().__init__(
            source_id=source_id,
            fetch_strategy=FetchStrategy.HTML_SEMANTIC,
            settings=settings,
            client=client,
            retry_wait_multiplier=0.0,
            polite_delay_seconds=0.0,
        )
        self.disabled_status = disabled_status
        self.reason = reason
        self.target_url = target_url

    def fetch_daily(self) -> Any:
        raise RuntimeError(f"Disabled source '{self.source_id}' must not perform network fetch")

    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        return []

    def run_daily(
        self,
        *,
        price_date: str | None = None,
        validator: ValidationEngine | None = None,
    ) -> ScrapeResult:
        target_date = price_date or today_jakarta_str()
        self.logger.warning(
            "Source skipped due to locked status",
            extra={
                "event": "source_disabled",
                "status": self.disabled_status.value,
                "url": self.target_url,
                "error": self.reason,
            },
        )
        return ScrapeResult(
            source_id=self.source_id,
            status=self.disabled_status,
            price_date=target_date,
            executed_at_utc=now_utc_iso(),
            fetch_strategy=None,
            records=[],
            quarantined=[],
            latency_ms=0.0,
            error=self.reason,
            metadata={"target_url": self.target_url, "bypass_attempted": False},
        )

    def run_backfill(
        self,
        *,
        start_date: str,
        end_date: str,
        validator: ValidationEngine | None = None,
    ) -> ScrapeResult:
        return ScrapeResult(
            source_id=self.source_id,
            status=self.disabled_status,
            price_date=end_date,
            executed_at_utc=now_utc_iso(),
            fetch_strategy=None,
            records=[],
            quarantined=[],
            latency_ms=0.0,
            error=self.reason,
            metadata={
                "target_url": self.target_url,
                "bypass_attempted": False,
                "start_date": start_date,
                "end_date": end_date,
            },
        )


def create_disabled_stubs(settings: PipelineSettings | None = None) -> list[DisabledSourceAdapter]:
    return [
        DisabledSourceAdapter(
            "logammulia",
            disabled_status=ScrapeStatus.DISABLED_WAF_BLOCKED,
            reason=(
                "Blocked by Akamai Edge WAF (HTTP 403 Access Denied). "
                "Antam distributor prices covered via galeri24, pegadaian, indogold, and anekalogam."
            ),
            target_url="https://logammulia.com/harga-hari-ini/emas",
            settings=settings,
        ),
        DisabledSourceAdapter(
            "pluang",
            disabled_status=ScrapeStatus.DISABLED_WAF_BLOCKED,
            reason="Blocked by Akamai Edge WAF (HTTP 403 Access Denied). No bypass attempted.",
            target_url="https://pluang.com/asset/gold",
            settings=settings,
        ),
        DisabledSourceAdapter(
            "sakumas",
            disabled_status=ScrapeStatus.DEFERRED_ORIGIN_DOWN,
            reason="Deferred: origin server unreachable (Cloudflare HTTP 522 timeout).",
            target_url="https://sakumas.asastapayment.com/",
            settings=settings,
        ),
    ]
