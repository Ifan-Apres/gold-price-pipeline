from datetime import datetime
import re
from typing import Any

from bs4 import BeautifulSoup

from src.core.config import now_utc_iso
from src.core.models import FetchStrategy, Granularity, ProductType, RawPriceRecord
from src.core.normalizers import parse_idr_price, zero_to_none

_PRICE_TEXT_RE = re.compile(r"(?:IDR|Rp\.?)\s*\d+(?:[.,]\d+)*", re.IGNORECASE)


def parse_lakuemas_body_html(
    html: str,
    price_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    """Parse ONLY body cards on lakuemas.com/harga (NEVER <meta name='description'> which is inverted)."""
    ts = scraped_at_utc or now_utc_iso()
    soup = BeautifulSoup(html, "html.parser")
    body = soup.body or soup

    # Explicitly strip <head> and <meta> tags so inverted meta descriptions can never be read.
    for meta_tag in body.find_all("meta"):
        meta_tag.decompose()

    buy_price: int | None = None
    buyback_price: int | None = None

    for heading in body.find_all(["h2", "h3", "h4"]):
        text = heading.get_text(" ", strip=True).upper()
        if "HARGA BELI EMAS" in text and len(text) < 60:
            price_el = heading.find_next(["h3", "h4", "p", "strong", "span"])
            if price_el:
                m = _PRICE_TEXT_RE.search(price_el.get_text(" ", strip=True))
                if m:
                    buy_price = zero_to_none(parse_idr_price(m.group(0)))
        elif "HARGA JUAL EMAS" in text and len(text) < 60:
            price_el = heading.find_next(["h3", "h4", "p", "strong", "span"])
            if price_el:
                m = _PRICE_TEXT_RE.search(price_el.get_text(" ", strip=True))
                if m:
                    buyback_price = zero_to_none(parse_idr_price(m.group(0)))

    if buy_price is None and buyback_price is None:
        raise ValueError("Failed to locate body HARGA BELI / HARGA JUAL cards on lakuemas.com/harga")

    return [
        RawPriceRecord(
            price_date=price_date,
            scraped_at_utc=ts,
            source_id="lakuemas",
            product_type=ProductType.DIGITAL_GOLD,
            brand="PLATFORM_SPOT",
            series="REGULER",
            weight_gram=1.0,
            customer_buy_price_idr=buy_price,
            customer_buyback_price_idr=buyback_price,
            granularity=Granularity.DAILY,
            raw_label=f"Lakuemas Body Card 1g ({price_date})",
            fetch_strategy=FetchStrategy.HTML_SEMANTIC,
        )
    ]


def _parse_1m_label_date(label: str) -> str:
    dt = datetime.strptime(label.strip(), "%d-%b-%y")
    return dt.strftime("%Y-%m-%d")


def _parse_1y_label_month(label: str) -> str:
    dt = datetime.strptime(label.strip(), "%b-%Y")
    return dt.strftime("%Y-%m-01")


def _dedup_side_by_date(labels: list[str], prices: list[Any], date_fn) -> dict[str, int]:
    """Keep the LAST intraday price per normalized date independently (never zip unequal arrays)."""
    out: dict[str, int] = {}
    for lbl, raw_p in zip(labels, prices):
        d_str = date_fn(lbl)
        p = zero_to_none(raw_p)
        if p is not None:
            out[d_str] = p
    return out


def parse_lakuemas_backfill(
    payload: dict[str, Any],
    start_date: str,
    end_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    ts = scraped_at_utc or now_utc_iso()
    records: list[RawPriceRecord] = []

    # 1. 1-month series -> independent per-side daily deduplication -> Granularity.DAILY
    buy_1m = (payload.get("buy_1m") or {}).get("data") or {}
    sell_1m = (payload.get("sell_1m") or {}).get("data") or {}
    buy_daily = _dedup_side_by_date(
        buy_1m.get("label") or [],
        buy_1m.get("buy_price") or [],
        _parse_1m_label_date,
    )
    sell_daily = _dedup_side_by_date(
        sell_1m.get("label") or [],
        sell_1m.get("sell_price") or [],
        _parse_1m_label_date,
    )
    for d_str in sorted(set(buy_daily) | set(sell_daily)):
        if not (start_date <= d_str <= end_date):
            continue
        records.append(
            RawPriceRecord(
                price_date=d_str,
                scraped_at_utc=ts,
                source_id="lakuemas",
                product_type=ProductType.DIGITAL_GOLD,
                brand="PLATFORM_SPOT",
                series="REGULER",
                weight_gram=1.0,
                customer_buy_price_idr=buy_daily.get(d_str),
                customer_buyback_price_idr=sell_daily.get(d_str),
                granularity=Granularity.DAILY,
                raw_label=f"Lakuemas 1M Dedup Daily ({d_str})",
                fetch_strategy=FetchStrategy.JSON_API,
            )
        )

    # 2. 1-year series -> explicitly tagged Granularity.MONTHLY
    buy_1y = (payload.get("buy_1y") or {}).get("data") or {}
    sell_1y = (payload.get("sell_1y") or {}).get("data") or {}
    buy_monthly = _dedup_side_by_date(
        buy_1y.get("label") or [],
        buy_1y.get("buy_price") or [],
        _parse_1y_label_month,
    )
    sell_monthly = _dedup_side_by_date(
        sell_1y.get("label") or [],
        sell_1y.get("sell_price") or [],
        _parse_1y_label_month,
    )
    start_month = start_date[:7]
    end_month = end_date[:7]
    for m_str in sorted(set(buy_monthly) | set(sell_monthly)):
        if not (start_month <= m_str[:7] <= end_month):
            continue
        records.append(
            RawPriceRecord(
                price_date=m_str,
                scraped_at_utc=ts,
                source_id="lakuemas",
                product_type=ProductType.DIGITAL_GOLD,
                brand="PLATFORM_SPOT",
                series="REGULER",
                weight_gram=1.0,
                customer_buy_price_idr=buy_monthly.get(m_str),
                customer_buyback_price_idr=sell_monthly.get(m_str),
                granularity=Granularity.MONTHLY,
                raw_label=f"Lakuemas 1Y Monthly ({m_str[:7]})",
                fetch_strategy=FetchStrategy.JSON_API,
            )
        )

    return records
