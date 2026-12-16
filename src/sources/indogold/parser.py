from typing import Any

from src.core.config import now_utc_iso
from src.core.models import FetchStrategy, Granularity, ProductType, RawPriceRecord
from src.core.normalizers import normalize_brand, normalize_series, parse_weight_gram, zero_to_none

INDOGOLD_PRODUCT_BRANDS: dict[str, str] = {
    "IDG_33": "INDOGOLD",
    "LM_1": "ANTAM",
    "UBS_5": "UBS",
}


def parse_indogold_table(
    product_code: str,
    payload: dict[str, Any],
    price_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    ts = scraped_at_utc or now_utc_iso()
    if payload.get("status") is not True:
        raise ValueError(f"IndoGold returned non-success status for {product_code}: {payload!r}")

    data = payload.get("data") or {}
    data_denom = data.get("data_denom") or {}
    if not isinstance(data_denom, dict) or not data_denom:
        raise ValueError(f"IndoGold missing data_denom for {product_code}")

    brand = INDOGOLD_PRODUCT_BRANDS.get(product_code, normalize_brand(product_code))
    records: list[RawPriceRecord] = []

    for denom_label, variants_map in data_denom.items():
        if not isinstance(variants_map, dict):
            continue
        weight_g = parse_weight_gram(denom_label)
        for variant_label, entry in variants_map.items():
            if not isinstance(entry, dict):
                continue
            buy_price = zero_to_none(entry.get("harga"))
            buyback_price = zero_to_none(entry.get("harga_buyback"))
            if buy_price is None and buyback_price is None:
                continue

            series = normalize_series(variant_label)
            records.append(
                RawPriceRecord(
                    price_date=price_date,
                    scraped_at_utc=ts,
                    source_id="indogold",
                    product_type=ProductType.PHYSICAL_BAR,
                    brand=brand,
                    series=series,
                    weight_gram=weight_g if weight_g is not None else denom_label,
                    customer_buy_price_idr=buy_price,
                    customer_buyback_price_idr=buyback_price,
                    granularity=Granularity.DAILY,
                    raw_label=f"IndoGold {product_code} ({brand}) | {variant_label} | {denom_label}g",
                    fetch_strategy=FetchStrategy.JSON_API,
                )
            )

    return records
