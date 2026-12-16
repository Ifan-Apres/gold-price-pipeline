from typing import Any

from src.core.config import now_utc_iso
from src.core.models import FetchStrategy, Granularity, ProductType, RawPriceRecord
from src.core.normalizers import normalize_series, zero_to_none


def parse_hrtagold_daily(
    payload: dict[str, Any],
    price_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    ts = scraped_at_utc or now_utc_iso()
    series_list = payload.get("data") or []
    if not isinstance(series_list, list) or not series_list:
        raise ValueError("HRTA Gold daily payload missing 'data' list")

    records: list[RawPriceRecord] = []
    for block in series_list:
        series_name = str(block.get("series") or "GOLD").strip()
        series_norm = normalize_series(series_name)
        updated = str(block.get("created_at") or payload.get("updated_date") or price_date)

        for row in block.get("prices") or []:
            gramasi = row.get("gramasi")
            buy_price = zero_to_none(row.get("price"))
            buyback_price = zero_to_none(row.get("buyback_price"))
            if buy_price is None and buyback_price is None:
                continue

            records.append(
                RawPriceRecord(
                    price_date=price_date,
                    scraped_at_utc=ts,
                    source_id="hrtagold",
                    product_type=ProductType.PHYSICAL_BAR,
                    brand="HRTA",
                    series=series_norm,
                    weight_gram=gramasi,
                    customer_buy_price_idr=buy_price,
                    customer_buyback_price_idr=buyback_price,
                    granularity=Granularity.DAILY,
                    raw_label=f"HRTA {series_name} {gramasi}g ({updated})",
                    fetch_strategy=FetchStrategy.JSON_API,
                )
            )
    return records
