from typing import Any

from src.core.config import now_utc_iso
from src.core.models import FetchStrategy, Granularity, ProductType, RawPriceRecord
from src.core.normalizers import extract_nuxt_data, normalize_brand, zero_to_none

GALERI24_CATEGORY_MAP: dict[str, tuple[ProductType, str, str]] = {
    "GALERI 24": (ProductType.PHYSICAL_BAR, "GALERI_24", "REGULER"),
    "DINAR G24": (ProductType.COIN_DINAR, "GALERI_24", "DINAR_G24"),
    "BABY GALERI 24": (ProductType.PHYSICAL_BAR, "GALERI_24", "BABY_GALERI_24"),
    "ANTAM": (ProductType.PHYSICAL_BAR, "ANTAM", "REGULER"),
    "UBS": (ProductType.PHYSICAL_BAR, "UBS", "REGULER"),
    "ANTAM MULIA RETRO": (ProductType.PHYSICAL_BAR, "ANTAM", "RETRO"),
    "ANTAM BATIK": (ProductType.PHYSICAL_BAR, "ANTAM", "BATIK"),
    "ANTAM NON PEGADAIAN": (ProductType.PHYSICAL_BAR, "ANTAM", "NON_PEGADAIAN"),
    "LOTUS ARCHI": (ProductType.PHYSICAL_BAR, "LOTUS_ARCHI", "REGULER"),
    "UBS DISNEY": (ProductType.PHYSICAL_BAR, "UBS", "DISNEY"),
    "UBS ELSA": (ProductType.PHYSICAL_BAR, "UBS", "ELSA"),
    "UBS ANNA": (ProductType.PHYSICAL_BAR, "UBS", "ANNA"),
    "UBS MICKEY FULLBODY": (ProductType.PHYSICAL_BAR, "UBS", "MICKEY_FULLBODY"),
    "LOTUS ARCHI GIFT": (ProductType.PHYSICAL_BAR, "LOTUS_ARCHI", "GIFT"),
    "UBS HELLO KITTY": (ProductType.PHYSICAL_BAR, "UBS", "HELLO_KITTY"),
    "BABY SERIES TUMBUHAN": (ProductType.PHYSICAL_BAR, "GALERI_24", "BABY_SERIES_TUMBUHAN"),
    "BABY SERIES INVESTASI": (ProductType.PHYSICAL_BAR, "GALERI_24", "BABY_SERIES_INVESTASI"),
    "BATIK SERIES": (ProductType.PHYSICAL_BAR, "GALERI_24", "BATIK_SERIES"),
    "SENTRA BUYBACK": (ProductType.PHYSICAL_BAR, "SENTRA_BUYBACK", "SENTRA_BUYBACK"),
}


def map_galeri24_vendor(vendor_name: str) -> tuple[ProductType, str, str]:
    key = vendor_name.strip().upper()
    if key in GALERI24_CATEGORY_MAP:
        return GALERI24_CATEGORY_MAP[key]
    return ProductType.PHYSICAL_BAR, normalize_brand(key), "REGULER"


def parse_galeri24_html(
    html: str,
    price_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    ts = scraped_at_utc or now_utc_iso()
    decoded = extract_nuxt_data(html)
    gold_prices = (decoded.get("data") or {}).get("goldPrice") or []
    if not isinstance(gold_prices, list) or not gold_prices:
        raise ValueError("Galeri24 __NUXT_DATA__ missing data.goldPrice list")

    records: list[RawPriceRecord] = []
    for item in gold_prices:
        if not isinstance(item, dict):
            continue
        vendor_name = str(item.get("vendorName") or "").strip()
        if not vendor_name:
            continue
        product_type, brand, series = map_galeri24_vendor(vendor_name)
        denom = item.get("denomination")
        sell_price = zero_to_none(item.get("sellingPrice"))
        buyback_price = zero_to_none(item.get("buybackPrice"))
        vendor_date = str(item.get("date") or price_date)

        if sell_price is None and buyback_price is None:
            continue

        records.append(
            RawPriceRecord(
                price_date=price_date,
                scraped_at_utc=ts,
                source_id="galeri24",
                product_type=product_type,
                brand=brand,
                series=series,
                weight_gram=denom,
                customer_buy_price_idr=sell_price,
                customer_buyback_price_idr=buyback_price,
                granularity=Granularity.DAILY,
                raw_label=f"Galeri24 | {vendor_name} | {denom}g | vendor_date={vendor_date}",
                fetch_strategy=FetchStrategy.JSON_API,
            )
        )

    return records
