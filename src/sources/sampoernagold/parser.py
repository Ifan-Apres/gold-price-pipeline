from typing import Any

from bs4 import BeautifulSoup

from src.core.config import now_utc_iso
from src.core.models import FetchStrategy, Granularity, ProductType, RawPriceRecord
from src.core.normalizers import normalize_jakarta_date, parse_weight_gram, zero_to_none


def parse_sampoernagold_html(
    html: str,
    price_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    """Semantic HTML table parser matching header text dynamically (zero positional assumptions)."""
    ts = scraped_at_utc or now_utc_iso()
    soup = BeautifulSoup(html, "html.parser")

    records: list[RawPriceRecord] = []
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        header_cells = [c.get_text(" ", strip=True).lower() for c in rows[0].find_all(["th", "td"])]
        if not header_cells:
            continue

        weight_idx = next((i for i, h in enumerate(header_cells) if "emas" in h or "gr" in h or "berat" in h), None)
        buy_idx = next((i for i, h in enumerate(header_cells) if "jual" in h), None)
        buyback_idx = next((i for i, h in enumerate(header_cells) if "buyback" in h or "beli" in h), None)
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
                    source_id="sampoernagold",
                    product_type=ProductType.PHYSICAL_BAR,
                    brand="SAMPOERNA_GOLD",
                    series="REGULER",
                    weight_gram=weight_g if weight_g is not None else weight_raw,
                    customer_buy_price_idr=buy_price,
                    customer_buyback_price_idr=buyback_price,
                    granularity=Granularity.DAILY,
                    raw_label=f"SampoernaGold {weight_raw}g ({price_date})",
                    fetch_strategy=FetchStrategy.HTML_SEMANTIC,
                )
            )
        if records:
            break

    if not records:
        raise ValueError("No valid gold price table matched semantic headers on sampoernagold.com")
    return records


def parse_sampoernagold_chart_backfill(
    chart_payload: list[list[Any]],
    start_date: str,
    end_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    """Parse /ajax/chart_daily_price?interval=all ([unix_sec, sell_price_1g]; buyback=None)."""
    ts = scraped_at_utc or now_utc_iso()
    if not isinstance(chart_payload, list) or not chart_payload:
        raise ValueError("SampoernaGold chart payload is empty or invalid")

    records: list[RawPriceRecord] = []
    for entry in chart_payload:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        unix_sec, raw_price = entry[0], entry[1]
        d_str = normalize_jakarta_date(int(unix_sec))
        if not (start_date <= d_str <= end_date):
            continue
        price = zero_to_none(raw_price)
        if price is None:
            continue
        records.append(
            RawPriceRecord(
                price_date=d_str,
                scraped_at_utc=ts,
                source_id="sampoernagold",
                product_type=ProductType.PHYSICAL_BAR,
                brand="SAMPOERNA_GOLD",
                series="REGULER",
                weight_gram=1.0,
                customer_buy_price_idr=price,
                customer_buyback_price_idr=None,
                granularity=Granularity.DAILY,
                raw_label=f"SampoernaGold Chart 1g sell-only ({d_str})",
                fetch_strategy=FetchStrategy.JSON_API,
            )
        )

    return records
