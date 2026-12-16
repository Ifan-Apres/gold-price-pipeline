from datetime import datetime, timezone
import json

import pytest

from src.core.models import FetchStrategy, GoldPriceRecord, Granularity, ProductType
from src.core.normalizers import (
    deduplicate_intraday_to_daily,
    extract_nuxt_data,
    normalize_brand,
    normalize_jakarta_date,
    normalize_series,
    parse_idr_price,
    parse_weight_gram,
    zero_to_none,
)


def test_parse_idr_price_variants():
    assert parse_idr_price("Rp 2.484.000") == 2484000
    assert parse_idr_price("IDR 2,226,000,-") == 2226000
    assert parse_idr_price("22570") == 22570
    assert parse_idr_price("Rp 1.250.000,00") == 1250000
    assert parse_idr_price("2,484,000.00") == 2484000
    assert parse_idr_price(2297000) == 2297000
    assert parse_idr_price("") is None
    assert parse_idr_price("NaN") is None
    assert parse_idr_price("N/A") is None
    assert parse_idr_price(float("nan")) is None
    assert parse_idr_price(True) is None
    assert parse_idr_price(0) == 0
    assert parse_idr_price(0, treat_zero_as_none=True) is None


def test_zero_to_none():
    assert zero_to_none(0) is None
    assert zero_to_none("0") is None
    assert zero_to_none("Rp 0") is None
    assert zero_to_none(1224000) == 1224000


def test_parse_weight_gram_variants():
    assert parse_weight_gram("0,5 gr") == pytest.approx(0.5)
    assert parse_weight_gram("0.01") == pytest.approx(0.01)
    assert parse_weight_gram("1,06g") == pytest.approx(1.06)
    assert parse_weight_gram("100 gram") == pytest.approx(100.0)
    assert parse_weight_gram("1 kilogram") == pytest.approx(1000.0)
    assert parse_weight_gram("0.5 kg") == pytest.approx(500.0)
    assert parse_weight_gram(1) == pytest.approx(1.0)
    assert parse_weight_gram("-1") is None
    assert parse_weight_gram("0") is None
    assert parse_weight_gram("invalid") is None
    assert parse_weight_gram(float("inf")) is None


def test_brand_and_series_normalization():
    assert normalize_brand("Galeri 24") == "GALERI_24"
    assert normalize_brand("lotus-archi") == "LOTUS_ARCHI"
    assert normalize_series("Baby Series Investasi") == "BABY_SERIES_INVESTASI"


def test_gold_price_record_pegadaian_001g_scaling_and_spread():
    rec = GoldPriceRecord(
        price_date="2026-12-16",
        scraped_at_utc="2026-12-16T02:30:00Z",
        source_id="pegadaian",
        product_type=ProductType.DIGITAL_GOLD,
        brand="platform_spot",
        series="tabungan_emas",
        weight_gram=0.01,
        customer_buy_price_idr=22570,
        customer_buyback_price_idr=21890,
        raw_label="Tabungan Emas 0.01 gr",
        fetch_strategy=FetchStrategy.JSON_API,
    )
    assert rec.brand == "PLATFORM_SPOT"
    assert rec.series == "TABUNGAN_EMAS"
    assert rec.price_per_gram_buy_idr == pytest.approx(2257000.0)
    assert rec.price_per_gram_buyback_idr == pytest.approx(2189000.0)
    assert rec.spread_idr == 680
    assert rec.spread_pct == pytest.approx((680 / 22570) * 100.0, rel=1e-4)


def test_weight_gram_canonical_rounding():
    rec = GoldPriceRecord(
        price_date="2026-12-16",
        scraped_at_utc="2026-12-16T02:30:00Z",
        source_id="galeri24",
        product_type=ProductType.COIN_DINAR,
        brand="GALERI_24",
        series="DINAR_G24",
        weight_gram=1.0600000000000003,
        customer_buy_price_idr=2394000,
        customer_buyback_price_idr=2306000,
        raw_label="DINAR G24 1.06g",
        fetch_strategy=FetchStrategy.JSON_API,
    )
    assert rec.weight_gram == 1.06
    assert rec.primary_key[4] == 1.06


def test_gold_price_record_sell_only_and_buyback_only():
    sell_only = GoldPriceRecord(
        price_date="2026-12-16",
        scraped_at_utc="2026-12-16T02:30:00Z",
        source_id="galeri24",
        product_type=ProductType.PHYSICAL_BAR,
        brand="GALERI_24",
        series="BATIK_SERIES",
        weight_gram=0.02,
        customer_buy_price_idr=101000,
        customer_buyback_price_idr=None,
        raw_label="BATIK SERIES 0.02g",
        fetch_strategy=FetchStrategy.JSON_API,
    )
    assert sell_only.price_per_gram_buy_idr == pytest.approx(5050000.0)
    assert sell_only.price_per_gram_buyback_idr is None
    assert sell_only.spread_idr is None
    assert sell_only.spread_pct is None

    buyback_only = GoldPriceRecord(
        price_date="2026-12-16",
        scraped_at_utc="2026-12-16T02:30:00Z",
        source_id="galeri24",
        product_type=ProductType.PHYSICAL_BAR,
        brand="SENTRA_BUYBACK",
        series="SENTRA_BUYBACK",
        weight_gram=0.5,
        customer_buy_price_idr=None,
        customer_buyback_price_idr=1036000,
        raw_label="SENTRA BUYBACK 0.5g",
        fetch_strategy=FetchStrategy.JSON_API,
    )
    assert buyback_only.price_per_gram_buyback_idr == pytest.approx(2072000.0)
    assert buyback_only.spread_idr is None


def test_extract_nuxt_data_decodes_reactive_references():
    payload = [
        ["Reactive", 1],
        {"data": 2, "serverRendered": 9},
        {"goldPrice": 3},
        [4],
        {"vendorName": 5, "denomination": 6, "sellingPrice": 7, "buybackPrice": 8, "createdAt": 10, "updatedAt": 10},
        "GALERI 24",
        0.5,
        1224000,
        1097000,
        True,
        "2026-12-16T00:00:00.000Z",
    ]
    html = f'<html><body><script id="__NUXT_DATA__" type="application/json">{json.dumps(payload)}</script></body></html>'
    decoded = extract_nuxt_data(html)
    gold_price = decoded["data"]["goldPrice"]
    assert len(gold_price) == 1
    assert gold_price[0]["vendorName"] == "GALERI 24"
    assert gold_price[0]["sellingPrice"] == 1224000
    assert gold_price[0]["createdAt"] == gold_price[0]["updatedAt"]


def test_normalize_jakarta_date_and_intraday_dedup():
    # 2026-12-15 18:00:00 UTC == 2026-12-16 01:00:00 WIB
    dt_utc = datetime(2026, 12, 15, 18, 0, 0, tzinfo=timezone.utc)
    assert normalize_jakarta_date(dt_utc) == "2026-12-16"
    assert normalize_jakarta_date(int(dt_utc.timestamp())) == "2026-12-16"

    r1 = GoldPriceRecord(
        price_date="2026-12-15",
        scraped_at_utc="2026-12-15T02:00:00Z",
        source_id="lakuemas",
        product_type=ProductType.DIGITAL_GOLD,
        brand="PLATFORM_SPOT",
        series="REGULER",
        weight_gram=1.0,
        customer_buy_price_idr=2210000,
        customer_buyback_price_idr=2140000,
        granularity=Granularity.INTRADAY,
        raw_label="Lakuemas 1g morning",
        fetch_strategy=FetchStrategy.JSON_API,
    )
    r2 = GoldPriceRecord(
        price_date="2026-12-15",
        scraped_at_utc="2026-12-15T08:00:00Z",
        source_id="lakuemas",
        product_type=ProductType.DIGITAL_GOLD,
        brand="PLATFORM_SPOT",
        series="REGULER",
        weight_gram=1.0,
        customer_buy_price_idr=2226000,
        customer_buyback_price_idr=2153000,
        granularity=Granularity.INTRADAY,
        raw_label="Lakuemas 1g afternoon",
        fetch_strategy=FetchStrategy.JSON_API,
    )
    daily = deduplicate_intraday_to_daily([r1, r2])
    assert len(daily) == 1
    assert daily[0].granularity == Granularity.DAILY
    assert daily[0].customer_buy_price_idr == 2226000
