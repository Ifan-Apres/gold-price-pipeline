from src.core.models import (
    FetchStrategy,
    GoldPriceRecord,
    Granularity,
    ProductType,
    RawPriceRecord,
)
from src.core.normalizers import zero_to_none
from src.core.validation import AnomalyGuard, ValidationEngine


def _make_raw(**overrides) -> RawPriceRecord:
    base = {
        "price_date": "2026-12-16",
        "scraped_at_utc": "2026-12-16T02:30:00Z",
        "source_id": "treasury",
        "product_type": ProductType.DIGITAL_GOLD,
        "brand": "PLATFORM_SPOT",
        "series": "REGULER",
        "weight_gram": 1.0,
        "customer_buy_price_idr": 2217197,
        "customer_buyback_price_idr": 2144097,
        "granularity": Granularity.DAILY,
        "raw_label": "Treasury 1g",
        "fetch_strategy": FetchStrategy.JSON_API,
    }
    base.update(overrides)
    return RawPriceRecord(**base)


def _make_valid(source_id: str, buy: int | None, buyback: int | None, **overrides) -> GoldPriceRecord:
    base = {
        "price_date": "2026-12-16",
        "scraped_at_utc": "2026-12-16T02:30:00Z",
        "source_id": source_id,
        "product_type": ProductType.DIGITAL_GOLD,
        "brand": "PLATFORM_SPOT",
        "series": "REGULER",
        "weight_gram": 1.0,
        "customer_buy_price_idr": buy,
        "customer_buyback_price_idr": buyback,
        "granularity": Granularity.DAILY,
        "raw_label": f"{source_id} 1g",
        "fetch_strategy": FetchStrategy.JSON_API,
    }
    base.update(overrides)
    return GoldPriceRecord(**base)


def test_validation_rejects_zero_nan_missing_and_inversion():
    engine = ValidationEngine()
    raws = [
        _make_raw(source_id="s_zero", customer_buy_price_idr=0, customer_buyback_price_idr=2100000),
        _make_raw(source_id="s_nan", customer_buy_price_idr="NaN", customer_buyback_price_idr=2100000),
        _make_raw(source_id="s_both_none", customer_buy_price_idr=None, customer_buyback_price_idr=None),
        _make_raw(
            source_id="lakuemas",
            customer_buy_price_idr=2153000,
            customer_buyback_price_idr=2226000,
            raw_label="Meta inverted test",
        ),
        _make_raw(source_id="s_bad_weight", weight_gram="0"),
    ]
    outcome = engine.validate_records(raws)
    assert outcome.valid == []
    codes = [q.rule_code for q in outcome.quarantined]
    assert codes == [
        "INVALID_PRICE_VALUE",
        "INVALID_PRICE_VALUE",
        "BOTH_PRICES_MISSING",
        "PRICE_INVERSION",
        "INVALID_WEIGHT",
    ]


def test_validation_accepts_galeri24_zero_to_none_sell_only_and_buyback_only():
    engine = ValidationEngine()
    raws = [
        _make_raw(
            source_id="galeri24",
            product_type=ProductType.PHYSICAL_BAR,
            brand="UBS",
            series="BATIK_SERIES",
            weight_gram=0.02,
            customer_buy_price_idr=zero_to_none(101000),
            customer_buyback_price_idr=zero_to_none(0),
            raw_label="BATIK SERIES 0.02g",
        ),
        _make_raw(
            source_id="galeri24",
            product_type=ProductType.PHYSICAL_BAR,
            brand="SENTRA_BUYBACK",
            series="SENTRA_BUYBACK",
            weight_gram=0.5,
            customer_buy_price_idr=zero_to_none(0),
            customer_buyback_price_idr=zero_to_none(1036000),
            raw_label="SENTRA BUYBACK 0.5g",
        ),
    ]
    outcome = engine.validate_records(raws)
    assert len(outcome.valid) == 2
    assert outcome.quarantined == []
    assert outcome.valid[0].customer_buyback_price_idr is None
    assert outcome.valid[1].customer_buy_price_idr is None


def test_anomaly_guard_cross_competitor_and_micro_bar_floor():
    guard = AnomalyGuard(median_deviation_pct=0.15, dod_deviation_pct=0.10)
    records = [
        _make_valid("treasury", 2217197, 2144097),
        _make_valid("lakuemas", 2226000, 2153000),
        _make_valid("pegadaian", 22570, 21890, weight_gram=0.01),  # 2,257,000/g & 2,189,000/g
        _make_valid("hrtagold", 2297000, 2161000, product_type=ProductType.PHYSICAL_BAR, brand="HRTA"),
        # Rogue spike > 15% above median
        _make_valid("rogue_src", 3000000, 2800000),
        # Micro-gram physical bar (0.001g Baby Galeri 24 at Rp 15,000 -> 15M/g) should NOT be falsely quarantined
        _make_valid(
            "galeri24",
            15000,
            10000,
            product_type=ProductType.PHYSICAL_BAR,
            brand="GALERI_24",
            series="BABY_GALERI_24",
            weight_gram=0.001,
        ),
        # Micro-gram absurdly low price (Rp 500 -> 500k/g) SHOULD be caught by lower sanity floor
        _make_valid(
            "galeri24",
            500,
            400,
            product_type=ProductType.PHYSICAL_BAR,
            brand="GALERI_24",
            series="BROKEN_MICRO",
            weight_gram=0.001,
        ),
    ]

    outcome = guard.check_batch(records)
    valid_keys = {(r.source_id, r.series) for r in outcome.valid}
    quar_keys = {(q.source_id, q.raw_record["series"], q.rule_code) for q in outcome.quarantined}

    assert ("treasury", "REGULER") in valid_keys
    assert ("galeri24", "BABY_GALERI_24") in valid_keys
    assert ("rogue_src", "REGULER", "ANOMALY_CROSS_COMPETITOR_MEDIAN") in quar_keys
    assert ("galeri24", "BROKEN_MICRO", "ANOMALY_CROSS_COMPETITOR_MEDIAN") in quar_keys


def test_anomaly_guard_dod_deviation():
    guard = AnomalyGuard(median_deviation_pct=0.15, dod_deviation_pct=0.10)
    prev = _make_valid("treasury", 2200000, 2130000, price_date="2026-12-15")
    curr_ok = _make_valid("treasury", 2250000, 2180000, price_date="2026-12-16")
    curr_spike = _make_valid("hrtagold", 2600000, 2400000, price_date="2026-12-16")
    prev_hrta = _make_valid("hrtagold", 2250000, 2150000, price_date="2026-12-15")

    previous_map = {
        prev.product_key: prev,
        prev_hrta.product_key: prev_hrta,
    }
    outcome = guard.check_batch([curr_ok, curr_spike], previous_prices=previous_map)
    assert len(outcome.valid) == 1
    assert outcome.valid[0].source_id == "treasury"
    assert len(outcome.quarantined) == 1
    assert outcome.quarantined[0].source_id == "hrtagold"
    assert outcome.quarantined[0].rule_code == "ANOMALY_DOD_DEVIATION"


def test_anomaly_guard_allows_coin_dinar_and_collector_series_without_skewing_median():
    guard = AnomalyGuard(median_deviation_pct=0.15, dod_deviation_pct=0.10)
    records = [
        _make_valid("treasury", 2217000, 2144000),
        _make_valid("lakuemas", 2226000, 2153000),
        _make_valid("pegadaian", 22570, 21890, weight_gram=0.01),
        # 22K Dinar (~15-20% below 24K or collector premium)
        _make_valid(
            "galeri24",
            2394000,
            1950000,
            product_type=ProductType.COIN_DINAR,
            brand="GALERI_24",
            series="DINAR_G24",
            weight_gram=1.06,
        ),
        # High-premium Batik / Disney collector editions (+25% above 24K median)
        _make_valid(
            "galeri24",
            2900000,
            2150000,
            product_type=ProductType.PHYSICAL_BAR,
            brand="ANTAM",
            series="BATIK",
            weight_gram=1.0,
        ),
        _make_valid(
            "pegadaian",
            1277000,
            None,
            product_type=ProductType.PHYSICAL_BAR,
            brand="UBS",
            series="DISNEY",
            weight_gram=0.5,
        ),
    ]
    outcome = guard.check_batch(records)
    assert len(outcome.valid) == 6
    assert outcome.quarantined == []


def test_check_backfill_chronological_and_monthly_exempt():
    guard = AnomalyGuard(median_deviation_pct=0.15, dod_deviation_pct=0.10)
    recs = [
        _make_valid("treasury", 900000, 860000, price_date="2022-01-01"),
        _make_valid("treasury", 910000, 870000, price_date="2022-01-02"),
        # Sudden 25% spike on 2022-01-03 -> should be quarantined, NOT used as t-1 for 2022-01-04
        _make_valid("treasury", 1200000, 1100000, price_date="2022-01-03"),
        _make_valid("treasury", 915000, 875000, price_date="2022-01-04"),
        # Monthly record with >10% MoM swing should NOT trigger daily DoD guard
        _make_valid("lakuemas", 2614000, 2546000, price_date="2026-02-01", granularity=Granularity.MONTHLY),
        _make_valid("lakuemas", 2950000, 2877000, price_date="2026-03-01", granularity=Granularity.MONTHLY),
    ]
    outcome = guard.check_backfill_chronological(recs)
    valid_dates = {(r.source_id, r.price_date, r.granularity) for r in outcome.valid}
    assert ("treasury", "2022-01-01", Granularity.DAILY) in valid_dates
    assert ("treasury", "2022-01-02", Granularity.DAILY) in valid_dates
    assert ("treasury", "2022-01-04", Granularity.DAILY) in valid_dates
    assert ("lakuemas", "2026-02-01", Granularity.MONTHLY) in valid_dates
    assert ("lakuemas", "2026-03-01", Granularity.MONTHLY) in valid_dates
    assert len(outcome.quarantined) == 1
    assert outcome.quarantined[0].price_date == "2022-01-03"
    assert outcome.quarantined[0].rule_code == "ANOMALY_DOD_DEVIATION"


def test_anti_cascading_quarantine_market_shock_accepted_and_isolated_rejected():
    guard = AnomalyGuard(median_deviation_pct=0.15, dod_deviation_pct=0.10)
    # Simulates Pegadaian 2026-01-30 -> 2026-02-03 >10% buyback drop confirmed by Treasury peer
    pegadaian_recs = [
        _make_valid("pegadaian", 30960, 29870, weight_gram=0.01, price_date="2026-01-30"),
        _make_valid("pegadaian", 28200, 26520, weight_gram=0.01, price_date="2026-01-31"),
        _make_valid("pegadaian", 28100, 26810, weight_gram=0.01, price_date="2026-02-01"),
        _make_valid("pegadaian", 28000, 26570, weight_gram=0.01, price_date="2026-02-02"),
        _make_valid("pegadaian", 28150, 26750, weight_gram=0.01, price_date="2026-02-03"),
    ]
    treasury_peers = [
        _make_valid("treasury", 3067737, 2966258, price_date="2026-01-30"),
        _make_valid("treasury", 2806875, 2713979, price_date="2026-01-31"),
        _make_valid("treasury", 2753908, 2661088, price_date="2026-02-01"),
        _make_valid("treasury", 2753908, 2661088, price_date="2026-02-02"),
        _make_valid("treasury", 2806668, 2713909, price_date="2026-02-03"),
    ]
    outcome = guard.check_backfill_chronological(pegadaian_recs, peer_records=treasury_peers)
    assert len(outcome.valid) == 5
    assert outcome.quarantined == []
    assert len(outcome.market_shocks) >= 1
    assert outcome.market_shocks[0]["reason"].startswith("MARKET_SHOCK_ACCEPTED")

    # Isolated >10% jump NOT confirmed by peers (and >20% without peer) must still quarantine
    isolated_bad = [
        _make_valid("pegadaian", 28150, 26750, weight_gram=0.01, price_date="2026-02-03"),
        _make_valid("pegadaian", 28150, 22000, weight_gram=0.01, price_date="2026-02-04"),
    ]
    peer_feb4 = [_make_valid("treasury", 2866111, 2771531, price_date="2026-02-04")]
    outcome_bad = guard.check_backfill_chronological(isolated_bad, peer_records=peer_feb4)
    assert len(outcome_bad.valid) == 1
    assert len(outcome_bad.quarantined) == 1
    assert outcome_bad.quarantined[0].rule_code == "ANOMALY_DOD_DEVIATION"

    # No-peer >20% jump must still quarantine
    no_peer_extreme = [
        _make_valid("pegadaian", 28150, 26750, weight_gram=0.01, price_date="2026-02-03"),
        _make_valid("pegadaian", 28150, 19000, weight_gram=0.01, price_date="2026-02-04"),
    ]
    outcome_extreme = guard.check_backfill_chronological(no_peer_extreme)
    assert len(outcome_extreme.quarantined) == 1
