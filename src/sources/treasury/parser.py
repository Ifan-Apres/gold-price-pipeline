from datetime import datetime
from typing import Any

from src.core.config import JAKARTA_TZ, now_utc_iso
from src.core.models import FetchStrategy, Granularity, ProductType, RawPriceRecord
from src.core.normalizers import normalize_jakarta_date, zero_to_none


def parse_treasury_datetime(raw_dt: str) -> tuple[str, str]:
    """Parse Treasury 'dd/mm/yy - HH:MM' (WIB) or ISO string into (YYYY-MM-DD, ISO-UTC)."""
    s = raw_dt.strip()
    try:
        dt_wib = datetime.strptime(s, "%d/%m/%y - %H:%M").replace(tzinfo=JAKARTA_TZ)
        return dt_wib.strftime("%Y-%m-%d"), dt_wib.astimezone().isoformat()
    except ValueError:
        d_str = normalize_jakarta_date(s)
        return d_str, now_utc_iso()


def _extract_prices_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
    attrs = (payload.get("data") or {}).get("attributes") or {}
    prices = attrs.get("prices") or []
    if not isinstance(prices, list) or not prices:
        raise ValueError("Treasury payload missing data.attributes.prices list")
    return prices


def parse_treasury_daily(
    payload: dict[str, Any],
    price_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    ts = scraped_at_utc or now_utc_iso()
    prices = _extract_prices_list(payload)
    latest = prices[-1]
    dt_raw = str(latest.get("datetime") or price_date)
    return [
        RawPriceRecord(
            price_date=price_date,
            scraped_at_utc=ts,
            source_id="treasury",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="REGULER",
            weight_gram=1.0,
            customer_buy_price_idr=zero_to_none(latest.get("buy_price")),
            customer_buyback_price_idr=zero_to_none(latest.get("sell_price")),
            granularity=Granularity.DAILY,
            raw_label=f"Treasury 1g ({dt_raw})",
            fetch_strategy=FetchStrategy.JSON_API,
        )
    ]


def parse_treasury_backfill(
    payload: dict[str, Any],
    start_date: str,
    end_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    ts = scraped_at_utc or now_utc_iso()
    prices = _extract_prices_list(payload)
    records: list[RawPriceRecord] = []

    for item in prices:
        dt_raw = str(item.get("datetime") or "")
        if not dt_raw:
            continue
        d_str, _ = parse_treasury_datetime(dt_raw)
        if not (start_date <= d_str <= end_date):
            continue
        buy = zero_to_none(item.get("buy_price"))
        sell = zero_to_none(item.get("sell_price"))
        if buy is None and sell is None:
            continue

        records.append(
            RawPriceRecord(
                price_date=d_str,
                scraped_at_utc=ts,
                source_id="treasury",
                product_type=ProductType.DIGITAL_GOLD,
                brand="PLATFORM_SPOT",
                series="REGULER",
                weight_gram=1.0,
                customer_buy_price_idr=buy,
                customer_buyback_price_idr=sell,
                granularity=Granularity.DAILY,
                raw_label=f"Treasury Chart 1g ({dt_raw})",
                fetch_strategy=FetchStrategy.JSON_API,
            )
        )

    return records
