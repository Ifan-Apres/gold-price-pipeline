import re
from typing import Any

from bs4 import BeautifulSoup

from src.core.config import now_utc_iso
from src.core.models import FetchStrategy, Granularity, ProductType, RawPriceRecord
from src.core.normalizers import normalize_jakarta_date, parse_idr_price, parse_weight_gram, zero_to_none

_PRICE_RE = re.compile(r"Rp\.?\s*\d+(?:[.,]\d+)*", re.IGNORECASE)


def parse_anekalogam_html(
    html: str,
    price_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    """Semantic parser for Aneka Logam spot card + Certicard table (ignores FX Mata Uang table)."""
    ts = scraped_at_utc or now_utc_iso()
    soup = BeautifulSoup(html, "html.parser")
    records: list[RawPriceRecord] = []

    # 1. Semantic spot card: match 'Harga Jual' / 'Harga Beli' headings outside <table>
    spot_buy: int | None = None
    spot_buyback: int | None = None
    for h in soup.find_all(["h1", "h2", "h3", "h4", "strong"]):
        if h.find_parent("table") is not None:
            continue
        ht = h.get_text(" ", strip=True).lower()
        if len(ht) > 30:
            continue
        if "harga jual" not in ht and "harga beli" not in ht:
            continue
        container_text = h.parent.get_text(" ", strip=True) if h.parent else ""
        m = _PRICE_RE.search(container_text)
        if not m:
            continue
        val = zero_to_none(parse_idr_price(m.group(0)))
        if "harga jual" in ht and spot_buy is None:
            spot_buy = val
        elif "harga beli" in ht and spot_buyback is None:
            spot_buyback = val

    if spot_buy is not None or spot_buyback is not None:
        records.append(
            RawPriceRecord(
                price_date=price_date,
                scraped_at_utc=ts,
                source_id="anekalogam",
                product_type=ProductType.PHYSICAL_BAR,
                brand="ANTAM",
                series="SPOT_100G_PER_GRAM",
                weight_gram=1.0,
                customer_buy_price_idr=spot_buy,
                customer_buyback_price_idr=spot_buyback,
                granularity=Granularity.DAILY,
                raw_label=f"AnekaLogam Spot 100g/g ({price_date})",
                fetch_strategy=FetchStrategy.HTML_SEMANTIC,
            )
        )

    # 2. Semantic Certicard gold table: match headers with 'emas'/'lm', 'jual', 'beli' (skip 'mata uang' FX table)
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        headers = [c.get_text(" ", strip=True).lower() for c in rows[0].find_all(["th", "td"])]
        if not headers or any("mata uang" in h for h in headers):
            continue

        weight_idx = next((i for i, h in enumerate(headers) if "emas" in h or "lm" in h or "gram" in h), None)
        buy_idx = next((i for i, h in enumerate(headers) if "jual" in h), None)
        buyback_idx = next((i for i, h in enumerate(headers) if "beli" in h or "buyback" in h), None)
        if weight_idx is None or buy_idx is None:
            continue

        for tr in rows[1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) <= max(weight_idx, buy_idx, buyback_idx or 0):
                continue
            weight_raw = cells[weight_idx]
            weight_g = parse_weight_gram(weight_raw)
            buy_price = zero_to_none(cells[buy_idx])
            buyback_price = zero_to_none(cells[buyback_idx]) if buyback_idx is not None else None
            if buy_price is None and buyback_price is None:
                continue

            records.append(
                RawPriceRecord(
                    price_date=price_date,
                    scraped_at_utc=ts,
                    source_id="anekalogam",
                    product_type=ProductType.PHYSICAL_BAR,
                    brand="ANTAM",
                    series="CERTICARD",
                    weight_gram=weight_g if weight_g is not None else weight_raw,
                    customer_buy_price_idr=buy_price,
                    customer_buyback_price_idr=buyback_price,
                    granularity=Granularity.DAILY,
                    raw_label=f"AnekaLogam Certicard {weight_raw} ({price_date})",
                    fetch_strategy=FetchStrategy.HTML_SEMANTIC,
                )
            )

    if not records:
        raise ValueError("No valid gold spot or Certicard table found on anekalogam.co.id")
    return records


def parse_anekalogam_backfill(
    chart_payload: list[list[Any]],
    start_date: str,
    end_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    """Parse /getgoldrate as-is (2024-01-03..2026-06-19) with ZERO gap interpolation."""
    ts = scraped_at_utc or now_utc_iso()
    if not isinstance(chart_payload, list) or not chart_payload:
        raise ValueError("AnekaLogam /getgoldrate payload is empty or invalid")

    records: list[RawPriceRecord] = []
    for entry in chart_payload:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        unix_ms, raw_price = entry[0], entry[1]
        d_str = normalize_jakarta_date(int(unix_ms))
        if not (start_date <= d_str <= end_date):
            continue
        price = zero_to_none(raw_price)
        if price is None:
            continue
        records.append(
            RawPriceRecord(
                price_date=d_str,
                scraped_at_utc=ts,
                source_id="anekalogam",
                product_type=ProductType.PHYSICAL_BAR,
                brand="ANTAM",
                series="LM_BARU",
                weight_gram=1.0,
                customer_buy_price_idr=price,
                customer_buyback_price_idr=None,
                granularity=Granularity.DAILY,
                raw_label=f"AnekaLogam Chart lmbaru 1g ({d_str})",
                fetch_strategy=FetchStrategy.JSON_API,
            )
        )

    return records
