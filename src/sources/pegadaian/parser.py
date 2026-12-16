from typing import Any

from src.core.config import now_utc_iso
from src.core.models import FetchStrategy, Granularity, ProductType, RawPriceRecord
from src.core.normalizers import normalize_brand, parse_idr_price, parse_weight_gram, zero_to_none

VENDOR_BRAND_SERIES_MAP: dict[str, tuple[str, str]] = {
    "GALERI 24": ("GALERI_24", "REGULER"),
    "ANTAM": ("ANTAM", "REGULER"),
    "UBS": ("UBS", "REGULER"),
    "ANTAM MULIA RETRO": ("ANTAM", "RETRO"),
    "LOTUS ARCHI": ("LOTUS_ARCHI", "REGULER"),
    "UBS DISNEY": ("UBS", "DISNEY"),
    "UBS ANNA": ("UBS", "ANNA"),
    "UBS ELSA": ("UBS", "ELSA"),
    "UBS MICKEY FULLBODY": ("UBS", "MICKEY_FULLBODY"),
    "BATIK SERIES": ("GALERI_24", "BATIK_SERIES"),
}


def _map_vendor(nama_vendor: str) -> tuple[str, str]:
    key = nama_vendor.strip().upper()
    if key in VENDOR_BRAND_SERIES_MAP:
        return VENDOR_BRAND_SERIES_MAP[key]
    return normalize_brand(key), "REGULER"


def parse_pegadaian_daily(
    prices_payload: dict[str, Any],
    table_payload: dict[str, Any],
    price_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    ts = scraped_at_utc or now_utc_iso()
    records: list[RawPriceRecord] = []

    spot_data = prices_payload.get("data") or {}
    if spot_data:
        unit_gram = parse_weight_gram(spot_data.get("unit", "0.01")) or 0.01
        tgl = spot_data.get("tglBerlaku", price_date)
        records.append(
            RawPriceRecord(
                price_date=price_date,
                scraped_at_utc=ts,
                source_id="pegadaian",
                product_type=ProductType.DIGITAL_GOLD,
                brand="PLATFORM_SPOT",
                series="TABUNGAN_EMAS",
                weight_gram=unit_gram,
                # Merchant sell price (hargaJual) = customer buy price; merchant buy (hargaBeli) = customer buyback.
                customer_buy_price_idr=spot_data.get("hargaJual"),
                customer_buyback_price_idr=zero_to_none(spot_data.get("hargaBeli")),
                granularity=Granularity.DAILY,
                raw_label=f"Tabungan Emas {unit_gram}g ({tgl})",
                fetch_strategy=FetchStrategy.JSON_API,
            )
        )

    for vendor_block in table_payload.get("data") or []:
        nama_vendor = str(vendor_block.get("namaVendor") or "").strip()
        if not nama_vendor:
            continue
        brand, series = _map_vendor(nama_vendor)
        tgl = str(vendor_block.get("tglBerlaku") or price_date)

        for detail in vendor_block.get("hargaMuliaDetails") or []:
            sell_val = parse_idr_price(detail.get("hargaJual"))
            buyback_val = zero_to_none(detail.get("hargaBeli"))
            if (sell_val is None or sell_val <= 0) and buyback_val is None:
                continue
            weight_gram = detail.get("berat")
            records.append(
                RawPriceRecord(
                    price_date=price_date,
                    scraped_at_utc=ts,
                    source_id="pegadaian",
                    product_type=ProductType.PHYSICAL_BAR,
                    brand=brand,
                    series=series,
                    weight_gram=weight_gram,
                    customer_buy_price_idr=sell_val if (sell_val is not None and sell_val > 0) else None,
                    customer_buyback_price_idr=buyback_val,
                    granularity=Granularity.DAILY,
                    raw_label=f"Pegadaian {nama_vendor} {weight_gram}g ({tgl})",
                    fetch_strategy=FetchStrategy.JSON_API,
                )
            )

    return records


def parse_pegadaian_chart_backfill(
    chart_payload: dict[str, Any],
    start_date: str,
    end_date: str,
    *,
    scraped_at_utc: str | None = None,
) -> list[RawPriceRecord]:
    ts = scraped_at_utc or now_utc_iso()
    all_grafik = (chart_payload.get("data") or {}).get("allGrafik") or []

    def _longest_series(tipe_name: str) -> dict[str, tuple[int | None, float]]:
        best_list: list[dict[str, Any]] = []
        for g in all_grafik:
            if str(g.get("tipe", "")).lower() != tipe_name:
                continue
            pl = (g.get("jsonFluktuasi") or {}).get("priceList") or []
            if len(pl) > len(best_list):
                best_list = pl

        out: dict[str, tuple[int | None, float]] = {}
        for item in best_list:
            last_upd = str(item.get("lastUpdate") or "")
            if len(last_upd) < 10:
                continue
            d_str = last_upd[:10]
            price = parse_idr_price(item.get("harga"))
            unit_g = parse_weight_gram(item.get("unit", "0.01")) or 0.01
            out[d_str] = (price, unit_g)
        return out

    jual_by_date = _longest_series("jual")
    beli_by_date = _longest_series("beli")
    all_dates = sorted(d for d in (set(jual_by_date) | set(beli_by_date)) if start_date <= d <= end_date)

    records: list[RawPriceRecord] = []
    for d in all_dates:
        buy_val, unit_g = jual_by_date.get(d, (None, 0.01))
        buyback_val, unit_g_b = beli_by_date.get(d, (None, unit_g))
        unit = unit_g or unit_g_b or 0.01
        records.append(
            RawPriceRecord(
                price_date=d,
                scraped_at_utc=ts,
                source_id="pegadaian",
                product_type=ProductType.DIGITAL_GOLD,
                brand="PLATFORM_SPOT",
                series="TABUNGAN_EMAS",
                weight_gram=unit,
                customer_buy_price_idr=zero_to_none(buy_val),
                customer_buyback_price_idr=zero_to_none(buyback_val),
                granularity=Granularity.DAILY,
                raw_label=f"Pegadaian Chart Tabungan Emas {unit}g ({d})",
                fetch_strategy=FetchStrategy.JSON_API,
            )
        )
    return records
