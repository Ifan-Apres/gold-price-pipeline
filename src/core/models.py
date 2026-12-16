from datetime import date
from enum import Enum
import math
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ProductType(str, Enum):
    DIGITAL_GOLD = "digital_gold"
    PHYSICAL_BAR = "physical_bar"
    COIN_DINAR = "coin_dinar"


class FetchStrategy(str, Enum):
    JSON_API = "json_api"
    HTML_SEMANTIC = "html_semantic"
    BROWSER_XHR = "browser_xhr"


class Granularity(str, Enum):
    DAILY = "daily"
    INTRADAY = "intraday"
    MONTHLY = "monthly"


class ScrapeStatus(str, Enum):
    OK = "OK"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    ANOMALY_QUARANTINED = "ANOMALY_QUARANTINED"
    DISABLED_WAF_BLOCKED = "DISABLED_WAF_BLOCKED"
    DEFERRED_ORIGIN_DOWN = "DEFERRED_ORIGIN_DOWN"


class RawPriceRecord(BaseModel):
    """Unvalidated record produced by per-source parsers before ValidationEngine checks."""

    model_config = ConfigDict(extra="allow")

    price_date: str
    scraped_at_utc: str
    source_id: str
    product_type: ProductType
    brand: str
    series: str
    weight_gram: float | int | str | None
    customer_buy_price_idr: int | float | str | None = None
    customer_buyback_price_idr: int | float | str | None = None
    granularity: Granularity = Granularity.DAILY
    source_currency: str = "IDR"
    raw_label: str
    fetch_strategy: FetchStrategy
    raw_payload: dict[str, Any] | None = None


class GoldPriceRecord(BaseModel):
    """Strict normalized Data Contract enforced prior to storage."""

    model_config = ConfigDict(str_strip_whitespace=True)

    price_date: str
    scraped_at_utc: str
    source_id: str
    product_type: ProductType
    brand: str
    series: str
    weight_gram: float = Field(gt=0)
    customer_buy_price_idr: int | None = Field(default=None, gt=0)
    customer_buyback_price_idr: int | None = Field(default=None, gt=0)
    price_per_gram_buy_idr: float | None = Field(default=None, gt=0)
    price_per_gram_buyback_idr: float | None = Field(default=None, gt=0)
    spread_idr: int | None = None
    spread_pct: float | None = None
    granularity: Granularity = Granularity.DAILY
    source_currency: str = "IDR"
    raw_label: str = Field(min_length=1)
    fetch_strategy: FetchStrategy

    @field_validator("price_date")
    @classmethod
    def _validate_price_date(cls, value: str) -> str:
        if not _DATE_RE.match(value):
            raise ValueError(f"price_date must be YYYY-MM-DD, got {value!r}")
        date.fromisoformat(value)
        return value

    @field_validator("source_id")
    @classmethod
    def _validate_source_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("source_id must not be empty")
        return cleaned

    @field_validator("brand", "series")
    @classmethod
    def _normalize_identifier(cls, value: str) -> str:
        cleaned = re.sub(r"[\s\-]+", "_", value.strip().upper())
        cleaned = re.sub(r"_+", "_", cleaned).strip("_")
        if not cleaned:
            raise ValueError("brand/series must not be empty")
        return cleaned

    @field_validator("weight_gram")
    @classmethod
    def _validate_finite_weight(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"weight_gram must be finite and > 0, got {value!r}")
        return round(float(value), 4)

    @field_validator("source_currency")
    @classmethod
    def _validate_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned != "IDR":
            raise ValueError(f"source_currency must be 'IDR', got {value!r}")
        return cleaned

    @model_validator(mode="after")
    def _enforce_contract_and_compute_metrics(self) -> "GoldPriceRecord":
        if self.customer_buy_price_idr is None and self.customer_buyback_price_idr is None:
            raise ValueError("At least one of customer_buy_price_idr or customer_buyback_price_idr must be > 0")

        if (
            self.customer_buy_price_idr is not None
            and self.customer_buyback_price_idr is not None
            and self.customer_buy_price_idr < self.customer_buyback_price_idr
        ):
            raise ValueError(
                f"Price inversion detected: customer_buy_price_idr ({self.customer_buy_price_idr}) "
                f"< customer_buyback_price_idr ({self.customer_buyback_price_idr})"
            )

        self.price_per_gram_buy_idr = (
            round(self.customer_buy_price_idr / self.weight_gram, 2)
            if self.customer_buy_price_idr is not None
            else None
        )
        self.price_per_gram_buyback_idr = (
            round(self.customer_buyback_price_idr / self.weight_gram, 2)
            if self.customer_buyback_price_idr is not None
            else None
        )

        if self.customer_buy_price_idr is not None and self.customer_buyback_price_idr is not None:
            self.spread_idr = self.customer_buy_price_idr - self.customer_buyback_price_idr
            self.spread_pct = round((self.spread_idr / self.customer_buy_price_idr) * 100.0, 4)
        else:
            self.spread_idr = None
            self.spread_pct = None

        return self

    @property
    def primary_key(self) -> tuple[str, str, str, str, float, str]:
        return (
            self.price_date,
            self.source_id,
            self.brand,
            self.series,
            self.weight_gram,
            self.granularity.value,
        )

    @property
    def product_key(self) -> tuple[str, str, str, float]:
        return (self.source_id, self.brand, self.series, self.weight_gram)


class QuarantineRecord(BaseModel):
    source_id: str
    price_date: str
    quarantined_at_utc: str
    rule_code: str
    reason: str
    raw_record: dict[str, Any]


class ScrapeResult(BaseModel):
    source_id: str
    status: ScrapeStatus
    price_date: str
    executed_at_utc: str
    fetch_strategy: FetchStrategy | None = None
    records: list[GoldPriceRecord] = Field(default_factory=list)
    quarantined: list[QuarantineRecord] = Field(default_factory=list)
    latency_ms: float = 0.0
    error: str | None = None
    raw_snapshot_on_failure: str | dict[str, Any] | list[Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
