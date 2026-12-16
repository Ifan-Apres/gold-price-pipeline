from abc import ABC, abstractmethod
import re
import time
from typing import Any

from bs4 import BeautifulSoup
import httpx
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential

from src.core.config import PipelineSettings, load_settings, now_utc_iso, today_jakarta_str
from src.core.logging_utils import get_logger
from src.core.models import (
    FetchStrategy,
    RawPriceRecord,
    ScrapeResult,
    ScrapeStatus,
)
from src.core.validation import ValidationEngine

DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
}


class RetryableHttpError(Exception):
    """Raised on transient HTTP 429 or 5xx responses eligible for tenacity retry."""

    def __init__(self, status_code: int, url: str, message: str = "") -> None:
        self.status_code = status_code
        self.url = url
        super().__init__(f"HTTP {status_code} for {url}: {message}")


class NonRetryableHttpError(Exception):
    """Raised on 4xx client/WAF errors (400/401/403/404/422) — fail fast without retry."""

    def __init__(self, status_code: int, url: str, message: str = "") -> None:
        self.status_code = status_code
        self.url = url
        super().__init__(f"HTTP {status_code} for {url}: {message}")


class CsrfExtractionError(Exception):
    """Raised when an expected CSRF token cannot be found in the initial GET response."""


def _is_retryable_exception(exc: BaseException) -> bool:
    return isinstance(
        exc,
        (
            RetryableHttpError,
            httpx.TimeoutException,
            httpx.NetworkError,
            httpx.RemoteProtocolError,
        ),
    )


class BaseScraper(ABC):
    """Abstract base scraper with strict timeouts, retry/backoff, cookie jar, and CSRF helpers."""

    supports_backfill: bool = False

    def __init__(
        self,
        source_id: str,
        fetch_strategy: FetchStrategy,
        *,
        settings: PipelineSettings | None = None,
        client: httpx.Client | None = None,
        retry_wait_multiplier: float = 1.0,
        polite_delay_seconds: float | None = None,
    ) -> None:
        self.source_id = source_id.strip().lower()
        self.fetch_strategy = fetch_strategy
        self.settings = settings or load_settings()
        self.retry_wait_multiplier = retry_wait_multiplier
        self.polite_delay_seconds = (
            polite_delay_seconds
            if polite_delay_seconds is not None
            else self.settings.http_polite_delay_seconds
        )
        self._owns_client = client is None
        self.client = client or httpx.Client(
            timeout=self.settings.http_timeout_seconds,
            headers=dict(DEFAULT_HEADERS),
            follow_redirects=True,
        )
        self._request_count = 0
        self.logger = get_logger(f"scraper.{self.source_id}", source_id=self.source_id, level=self.settings.log_level)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> "BaseScraper":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _apply_polite_delay(self) -> None:
        if self._request_count > 0 and self.polite_delay_seconds > 0:
            time.sleep(self.polite_delay_seconds)
        self._request_count += 1

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        self._apply_polite_delay()

        def _do_request() -> httpx.Response:
            response = self.client.request(method, url, **kwargs)
            if response.status_code == 429 or 500 <= response.status_code < 600:
                snippet = response.text[:200].replace("\n", " ").strip()
                raise RetryableHttpError(response.status_code, url, snippet)
            if response.status_code >= 400:
                snippet = response.text[:200].replace("\n", " ").strip()
                raise NonRetryableHttpError(response.status_code, url, snippet)
            return response

        retrying = Retrying(
            stop=stop_after_attempt(self.settings.http_max_retries),
            wait=wait_exponential(multiplier=self.retry_wait_multiplier, min=0, max=10),
            retry=retry_if_exception(_is_retryable_exception),
            reraise=True,
        )
        return retrying(_do_request)

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    # --- Built-in Session & CSRF Helpers ---

    def fetch_csrf_from_meta(self, url: str, *, meta_name: str = "csrf-token") -> tuple[str, str]:
        """GET target page (populating session cookies) and extract <meta name='csrf-token'>."""
        resp = self.get(url)
        html = resp.text
        soup = BeautifulSoup(html, "html.parser")
        tag = soup.find("meta", attrs={"name": meta_name})
        token = (tag.get("content") if tag else None) or ""
        token = str(token).strip()
        if not token:
            raise CsrfExtractionError(f"Missing <meta name='{meta_name}'> token on {url}")
        return token, html

    def fetch_csrf_from_regex(self, url: str, pattern: str) -> tuple[str, str]:
        """GET target page (populating session cookies) and extract token via regex group(1)."""
        resp = self.get(url)
        html = resp.text
        match = re.search(pattern, html)
        if not match or not match.group(1).strip():
            raise CsrfExtractionError(f"CSRF regex pattern {pattern!r} did not match on {url}")
        return match.group(1).strip(), html

    def post_with_csrf(
        self,
        url: str,
        csrf_token: str,
        *,
        json_body: dict[str, Any] | None = None,
        form_data: dict[str, Any] | None = None,
        csrf_header: str = "X-CSRF-TOKEN",
        referer: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Send POST using active session cookie jar + CSRF header."""
        headers: dict[str, str] = {
            csrf_header: csrf_token,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/plain, */*",
        }
        if referer:
            headers["Referer"] = referer
        if extra_headers:
            headers.update(extra_headers)

        kwargs: dict[str, Any] = {"headers": headers}
        if json_body is not None:
            kwargs["json"] = json_body
        elif form_data is not None:
            kwargs["data"] = form_data
        return self.post(url, **kwargs)

    # --- Source Contract Methods ---

    @abstractmethod
    def fetch_daily(self) -> Any:
        """Fetch raw daily payload from target source."""

    @abstractmethod
    def parse_daily(self, raw_payload: Any, price_date: str) -> list[RawPriceRecord]:
        """Parse raw daily payload semantically into unvalidated RawPriceRecord list."""

    def fetch_backfill(self, start_date: str, end_date: str) -> Any:
        raise NotImplementedError(f"{self.source_id} does not support historical backfill")

    def parse_backfill(self, raw_payload: Any, start_date: str, end_date: str) -> list[RawPriceRecord]:
        raise NotImplementedError(f"{self.source_id} does not support historical backfill")

    # --- Orchestration Templates (Zero Silent Failure + Isolation) ---

    @staticmethod
    def _truncate_snapshot(raw_payload: Any, max_chars: int = 20000) -> str | dict[str, Any] | list[Any] | None:
        if raw_payload is None:
            return None
        if isinstance(raw_payload, (dict, list)):
            return raw_payload
        text = str(raw_payload)
        return text[:max_chars]

    def run_daily(
        self,
        *,
        price_date: str | None = None,
        validator: ValidationEngine | None = None,
    ) -> ScrapeResult:
        target_date = price_date or today_jakarta_str()
        val_engine = validator or ValidationEngine()
        started = time.perf_counter()
        raw_payload: Any = None

        try:
            raw_payload = self.fetch_daily()
            raw_records = self.parse_daily(raw_payload, target_date)
            outcome = val_engine.validate_records(raw_records)
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

            if not outcome.valid and outcome.quarantined:
                status = ScrapeStatus.ANOMALY_QUARANTINED
                error = f"All {len(outcome.quarantined)} parsed records failed validation"
                snapshot = self._truncate_snapshot(raw_payload)
            elif not outcome.valid and not outcome.quarantined:
                status = ScrapeStatus.FAILED
                error = "Zero records parsed (zero-silent-failure gate)"
                snapshot = self._truncate_snapshot(raw_payload)
            elif outcome.quarantined:
                status = ScrapeStatus.PARTIAL
                error = f"{len(outcome.quarantined)} records quarantined during validation"
                snapshot = None
            else:
                status = ScrapeStatus.OK
                error = None
                snapshot = None

            self.logger.info(
                "Daily scrape completed",
                extra={
                    "event": "run_daily",
                    "status": status.value,
                    "latency_ms": latency_ms,
                    "valid_count": len(outcome.valid),
                    "quarantined_count": len(outcome.quarantined),
                    "error": error,
                },
            )
            return ScrapeResult(
                source_id=self.source_id,
                status=status,
                price_date=target_date,
                executed_at_utc=now_utc_iso(),
                fetch_strategy=self.fetch_strategy,
                records=outcome.valid,
                quarantined=outcome.quarantined,
                latency_ms=latency_ms,
                error=error,
                raw_snapshot_on_failure=snapshot,
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            self.logger.error(
                "Daily scrape failed",
                extra={
                    "event": "run_daily_error",
                    "status": ScrapeStatus.FAILED.value,
                    "latency_ms": latency_ms,
                    "error": str(exc),
                },
            )
            return ScrapeResult(
                source_id=self.source_id,
                status=ScrapeStatus.FAILED,
                price_date=target_date,
                executed_at_utc=now_utc_iso(),
                fetch_strategy=self.fetch_strategy,
                latency_ms=latency_ms,
                error=f"{type(exc).__name__}: {exc}",
                raw_snapshot_on_failure=self._truncate_snapshot(raw_payload),
            )

    def run_backfill(
        self,
        *,
        start_date: str,
        end_date: str,
        validator: ValidationEngine | None = None,
    ) -> ScrapeResult:
        started = time.perf_counter()
        if not self.supports_backfill:
            return ScrapeResult(
                source_id=self.source_id,
                status=ScrapeStatus.FAILED,
                price_date=end_date,
                executed_at_utc=now_utc_iso(),
                fetch_strategy=self.fetch_strategy,
                latency_ms=0.0,
                error=f"Source '{self.source_id}' does not support historical backfill",
            )

        val_engine = validator or ValidationEngine()
        raw_payload: Any = None
        try:
            raw_payload = self.fetch_backfill(start_date, end_date)
            raw_records = self.parse_backfill(raw_payload, start_date, end_date)
            outcome = val_engine.validate_records(raw_records)
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

            if not outcome.valid and outcome.quarantined:
                status = ScrapeStatus.ANOMALY_QUARANTINED
                error = f"All {len(outcome.quarantined)} backfill records failed validation"
                snapshot = self._truncate_snapshot(raw_payload)
            elif not outcome.valid and not outcome.quarantined:
                status = ScrapeStatus.FAILED
                error = "Zero backfill records parsed (zero-silent-failure gate)"
                snapshot = self._truncate_snapshot(raw_payload)
            elif outcome.quarantined:
                status = ScrapeStatus.PARTIAL
                error = f"{len(outcome.quarantined)} backfill records quarantined"
                snapshot = None
            else:
                status = ScrapeStatus.OK
                error = None
                snapshot = None

            self.logger.info(
                "Backfill scrape completed",
                extra={
                    "event": "run_backfill",
                    "status": status.value,
                    "latency_ms": latency_ms,
                    "valid_count": len(outcome.valid),
                    "quarantined_count": len(outcome.quarantined),
                    "error": error,
                },
            )
            return ScrapeResult(
                source_id=self.source_id,
                status=status,
                price_date=end_date,
                executed_at_utc=now_utc_iso(),
                fetch_strategy=self.fetch_strategy,
                records=outcome.valid,
                quarantined=outcome.quarantined,
                latency_ms=latency_ms,
                error=error,
                raw_snapshot_on_failure=snapshot,
                metadata={"start_date": start_date, "end_date": end_date},
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            self.logger.error(
                "Backfill scrape failed",
                extra={
                    "event": "run_backfill_error",
                    "status": ScrapeStatus.FAILED.value,
                    "latency_ms": latency_ms,
                    "error": str(exc),
                },
            )
            return ScrapeResult(
                source_id=self.source_id,
                status=ScrapeStatus.FAILED,
                price_date=end_date,
                executed_at_utc=now_utc_iso(),
                fetch_strategy=self.fetch_strategy,
                latency_ms=latency_ms,
                error=f"{type(exc).__name__}: {exc}",
                raw_snapshot_on_failure=self._truncate_snapshot(raw_payload),
                metadata={"start_date": start_date, "end_date": end_date},
            )
