from collections import defaultdict
import statistics
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, Field, ValidationError

from src.core.config import now_utc_iso
from src.core.logging_utils import get_logger
from src.core.models import (
    GoldPriceRecord,
    Granularity,
    ProductType,
    QuarantineRecord,
    RawPriceRecord,
)
from src.core.normalizers import parse_idr_price, parse_weight_gram


class ValidationOutcome(BaseModel):
    valid: list[GoldPriceRecord] = Field(default_factory=list)
    quarantined: list[QuarantineRecord] = Field(default_factory=list)
    market_shocks: list[dict[str, Any]] = Field(default_factory=list)


class ValidationEngine:
    """Enforces the strict GoldPriceRecord Data Contract (zero silent failure)."""

    @staticmethod
    def _make_quarantine(
        raw: RawPriceRecord,
        rule_code: str,
        reason: str,
    ) -> QuarantineRecord:
        return QuarantineRecord(
            source_id=raw.source_id.strip().lower(),
            price_date=raw.price_date,
            quarantined_at_utc=now_utc_iso(),
            rule_code=rule_code,
            reason=reason,
            raw_record=raw.model_dump(mode="json"),
        )

    def validate_records(self, raw_records: Sequence[RawPriceRecord]) -> ValidationOutcome:
        deduped_valid: dict[tuple[str, str, str, str, float, str], GoldPriceRecord] = {}
        quarantined: list[QuarantineRecord] = []

        for raw in raw_records:
            weight = parse_weight_gram(raw.weight_gram)
            if weight is None:
                quarantined.append(
                    self._make_quarantine(
                        raw,
                        "INVALID_WEIGHT",
                        f"weight_gram is invalid or <= 0: {raw.weight_gram!r}",
                    )
                )
                continue

            buy_idr: int | None = None
            if raw.customer_buy_price_idr is not None:
                buy_idr = parse_idr_price(raw.customer_buy_price_idr, treat_zero_as_none=False)
                if buy_idr is None or buy_idr <= 0:
                    quarantined.append(
                        self._make_quarantine(
                            raw,
                            "INVALID_PRICE_VALUE",
                            f"customer_buy_price_idr is non-positive or unparseable: {raw.customer_buy_price_idr!r}",
                        )
                    )
                    continue

            buyback_idr: int | None = None
            if raw.customer_buyback_price_idr is not None:
                buyback_idr = parse_idr_price(raw.customer_buyback_price_idr, treat_zero_as_none=False)
                if buyback_idr is None or buyback_idr <= 0:
                    quarantined.append(
                        self._make_quarantine(
                            raw,
                            "INVALID_PRICE_VALUE",
                            f"customer_buyback_price_idr is non-positive or unparseable: {raw.customer_buyback_price_idr!r}",
                        )
                    )
                    continue

            if buy_idr is None and buyback_idr is None:
                quarantined.append(
                    self._make_quarantine(
                        raw,
                        "BOTH_PRICES_MISSING",
                        "At least one of customer_buy_price_idr or customer_buyback_price_idr must be > 0",
                    )
                )
                continue

            if buy_idr is not None and buyback_idr is not None and buy_idr < buyback_idr:
                quarantined.append(
                    self._make_quarantine(
                        raw,
                        "PRICE_INVERSION",
                        f"customer_buy_price_idr ({buy_idr}) < customer_buyback_price_idr ({buyback_idr})",
                    )
                )
                continue

            try:
                record = GoldPriceRecord(
                    price_date=raw.price_date,
                    scraped_at_utc=raw.scraped_at_utc,
                    source_id=raw.source_id,
                    product_type=raw.product_type,
                    brand=raw.brand,
                    series=raw.series,
                    weight_gram=weight,
                    customer_buy_price_idr=buy_idr,
                    customer_buyback_price_idr=buyback_idr,
                    granularity=raw.granularity,
                    source_currency=raw.source_currency,
                    raw_label=raw.raw_label,
                    fetch_strategy=raw.fetch_strategy,
                )
            except ValidationError as exc:
                quarantined.append(
                    self._make_quarantine(
                        raw,
                        "SCHEMA_VALIDATION_ERROR",
                        str(exc),
                    )
                )
                continue

            deduped_valid[record.primary_key] = record

        return ValidationOutcome(valid=list(deduped_valid.values()), quarantined=quarantined)


COLLECTOR_SERIES_KEYWORDS: tuple[str, ...] = (
    "BATIK",
    "DISNEY",
    "ELSA",
    "ANNA",
    "MICKEY",
    "HELLO_KITTY",
    "GIFT",
    "BABY",
)


def is_special_or_collector(rec: GoldPriceRecord, micro_bar_weight_threshold_g: float) -> bool:
    """Identify non-24K coin_dinar, collector/gift editions, and micro-gram bars."""
    if rec.product_type == ProductType.COIN_DINAR:
        return True
    if rec.product_type != ProductType.DIGITAL_GOLD and rec.weight_gram < micro_bar_weight_threshold_g:
        return True
    haystack = f"{rec.brand} {rec.series}"
    return any(kw in haystack for kw in COLLECTOR_SERIES_KEYWORDS)


class AnomalyGuard:
    """Detects cross-competitor median deviations and Day-over-Day (DoD) spikes."""

    def __init__(
        self,
        *,
        median_deviation_pct: float = 0.15,
        dod_deviation_pct: float = 0.10,
        min_competitor_sources: int = 3,
        micro_bar_weight_threshold_g: float = 0.5,
        collector_upper_deviation_pct: float = 0.60,
        dinar_lower_deviation_pct: float = 0.25,
        market_shock_peer_tolerance_pct: float = 0.10,
        isolated_no_peer_dod_pct: float = 0.20,
    ) -> None:
        self.median_deviation_pct = median_deviation_pct
        self.dod_deviation_pct = dod_deviation_pct
        self.min_competitor_sources = min_competitor_sources
        self.micro_bar_weight_threshold_g = micro_bar_weight_threshold_g
        self.collector_upper_deviation_pct = collector_upper_deviation_pct
        self.dinar_lower_deviation_pct = dinar_lower_deviation_pct
        self.market_shock_peer_tolerance_pct = market_shock_peer_tolerance_pct
        self.isolated_no_peer_dod_pct = isolated_no_peer_dod_pct
        self.logger = get_logger("anomaly_guard")

    def _compute_daily_baselines(
        self,
        records: Sequence[GoldPriceRecord],
        *,
        min_sources_override: int | None = None,
    ) -> dict[str, tuple[float | None, float | None]]:
        """Compute per-source equal-weighted 24K benchmark medians separately for buy & buyback."""
        min_sources = min_sources_override if min_sources_override is not None else self.min_competitor_sources
        by_date_source_buy: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        by_date_source_buyback: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

        for rec in records:
            if rec.granularity != Granularity.DAILY:
                continue
            if is_special_or_collector(rec, self.micro_bar_weight_threshold_g):
                continue
            if rec.price_per_gram_buy_idr is not None:
                by_date_source_buy[rec.price_date][rec.source_id].append(rec.price_per_gram_buy_idr)
            if rec.price_per_gram_buyback_idr is not None:
                by_date_source_buyback[rec.price_date][rec.source_id].append(rec.price_per_gram_buyback_idr)

        baselines: dict[str, tuple[float | None, float | None]] = {}
        all_dates = set(by_date_source_buy.keys()) | set(by_date_source_buyback.keys())
        for d in all_dates:
            buy_source_medians = [
                statistics.median(vals)
                for vals in by_date_source_buy[d].values()
                if vals
            ]
            buyback_source_medians = [
                statistics.median(vals)
                for vals in by_date_source_buyback[d].values()
                if vals
            ]
            med_buy = (
                statistics.median(buy_source_medians)
                if len(buy_source_medians) >= min_sources
                else None
            )
            med_buyback = (
                statistics.median(buyback_source_medians)
                if len(buyback_source_medians) >= min_sources
                else None
            )
            baselines[d] = (med_buy, med_buyback)
        return baselines

    def _check_median_deviation(
        self,
        rec: GoldPriceRecord,
        side: str,
        val: float,
        baseline: float,
    ) -> str | None:
        is_micro_physical = (
            rec.product_type != ProductType.DIGITAL_GOLD
            and rec.weight_gram < self.micro_bar_weight_threshold_g
        )
        if is_micro_physical:
            drop_pct = (baseline - val) / baseline
            if drop_pct > self.median_deviation_pct:
                return (
                    f"{side} ({val:,.2f} IDR/g) is {drop_pct * 100:.2f}% below cross-competitor "
                    f"median ({baseline:,.2f} IDR/g, limit {self.median_deviation_pct * 100:.1f}%)"
                )
            return None

        if rec.product_type == ProductType.COIN_DINAR:
            drop_pct = (baseline - val) / baseline
            rise_pct = (val - baseline) / baseline
            if drop_pct > self.dinar_lower_deviation_pct or rise_pct > self.collector_upper_deviation_pct:
                return (
                    f"{side} ({val:,.2f} IDR/g) outside coin_dinar bounds vs median "
                    f"({baseline:,.2f} IDR/g, -{self.dinar_lower_deviation_pct * 100:.0f}%/+{self.collector_upper_deviation_pct * 100:.0f}%)"
                )
            return None

        if is_special_or_collector(rec, self.micro_bar_weight_threshold_g):
            drop_pct = (baseline - val) / baseline
            rise_pct = (val - baseline) / baseline
            if drop_pct > self.median_deviation_pct or rise_pct > self.collector_upper_deviation_pct:
                return (
                    f"{side} ({val:,.2f} IDR/g) outside collector bounds vs median "
                    f"({baseline:,.2f} IDR/g, -{self.median_deviation_pct * 100:.0f}%/+{self.collector_upper_deviation_pct * 100:.0f}%)"
                )
            return None

        dev_pct = abs(val - baseline) / baseline
        if dev_pct > self.median_deviation_pct:
            return (
                f"{side} ({val:,.2f} IDR/g) deviates {dev_pct * 100:.2f}% from cross-competitor "
                f"median ({baseline:,.2f} IDR/g, limit {self.median_deviation_pct * 100:.1f}%)"
            )
        return None

    def _compute_peer_medians(
        self,
        peer_pool_by_date: Mapping[str, Sequence[GoldPriceRecord]],
        *,
        exclude_source_id: str,
        price_date: str,
    ) -> tuple[float | None, float | None]:
        """Compute same-date peer buy/buyback medians strictly excluding `exclude_source_id`."""
        by_src_buy: dict[str, list[float]] = defaultdict(list)
        by_src_buyback: dict[str, list[float]] = defaultdict(list)

        for r in peer_pool_by_date.get(price_date, ()):
            if r.granularity != Granularity.DAILY or r.source_id == exclude_source_id:
                continue
            if is_special_or_collector(r, self.micro_bar_weight_threshold_g):
                continue
            if r.price_per_gram_buy_idr is not None:
                by_src_buy[r.source_id].append(r.price_per_gram_buy_idr)
            if r.price_per_gram_buyback_idr is not None:
                by_src_buyback[r.source_id].append(r.price_per_gram_buyback_idr)

        buy_med = (
            statistics.median([statistics.median(v) for v in by_src_buy.values() if v])
            if by_src_buy
            else None
        )
        buyback_med = (
            statistics.median([statistics.median(v) for v in by_src_buyback.values() if v])
            if by_src_buyback
            else None
        )
        return buy_med, buyback_med

    def _evaluate_dod_with_peer_confirmation(
        self,
        rec: GoldPriceRecord,
        prev: GoldPriceRecord,
        peer_pool_by_date: Mapping[str, Sequence[GoldPriceRecord]],
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Return (quarantine_reason, market_shock_event) to prevent cascading anchor deadlock."""
        checks: list[tuple[str, float | None, float | None]] = [
            ("buy", rec.price_per_gram_buy_idr, prev.price_per_gram_buy_idr),
            ("buyback", rec.price_per_gram_buyback_idr, prev.price_per_gram_buyback_idr),
        ]
        peer_buy_med, peer_buyback_med = self._compute_peer_medians(
            peer_pool_by_date,
            exclude_source_id=rec.source_id,
            price_date=rec.price_date,
        )
        shock_event: dict[str, Any] | None = None

        for side, curr_val, prev_val in checks:
            if curr_val is None or prev_val is None or prev_val <= 0:
                continue
            dod_pct = abs(curr_val - prev_val) / prev_val
            if dod_pct <= self.dod_deviation_pct:
                continue

            peer_med = peer_buy_med if side == "buy" else peer_buyback_med
            if peer_med is not None and peer_med > 0:
                peer_dev = abs(curr_val - peer_med) / peer_med
                if peer_dev <= self.market_shock_peer_tolerance_pct:
                    shock_event = {
                        "source_id": rec.source_id,
                        "price_date": rec.price_date,
                        "side": side,
                        "prev_val": prev_val,
                        "curr_val": curr_val,
                        "dod_pct": round(dod_pct * 100, 2),
                        "peer_median": round(peer_med, 2),
                        "peer_deviation_pct": round(peer_dev * 100, 2),
                        "reason": "MARKET_SHOCK_ACCEPTED (peer-confirmed)",
                    }
                    self.logger.info(
                        "MARKET_SHOCK_ACCEPTED",
                        extra={"source_id": rec.source_id, "event": "MARKET_SHOCK_ACCEPTED", "status": "OK"},
                    )
                    continue
                return (
                    f"DoD {side} price/g changed {dod_pct * 100:.2f}% "
                    f"({prev_val:,.2f} -> {curr_val:,.2f}) and deviates {peer_dev * 100:.2f}% "
                    f"from peer median ({peer_med:,.2f}, limit {self.market_shock_peer_tolerance_pct * 100:.1f}%)",
                    None,
                )

            if dod_pct <= self.isolated_no_peer_dod_pct:
                shock_event = {
                    "source_id": rec.source_id,
                    "price_date": rec.price_date,
                    "side": side,
                    "prev_val": prev_val,
                    "curr_val": curr_val,
                    "dod_pct": round(dod_pct * 100, 2),
                    "peer_median": None,
                    "peer_deviation_pct": None,
                    "reason": "MARKET_SHOCK_ACCEPTED (no peer, <=20% tolerance)",
                }
                self.logger.info(
                    "MARKET_SHOCK_ACCEPTED",
                    extra={"source_id": rec.source_id, "event": "MARKET_SHOCK_ACCEPTED", "status": "OK"},
                )
                continue

            return (
                f"DoD {side} price/g changed {dod_pct * 100:.2f}% "
                f"({prev_val:,.2f} -> {curr_val:,.2f}, isolated limit {self.isolated_no_peer_dod_pct * 100:.1f}%)",
                None,
            )

        return None, shock_event

    def check_batch(
        self,
        records: Sequence[GoldPriceRecord],
        *,
        previous_prices: Mapping[tuple[str, str, str, float], GoldPriceRecord] | None = None,
        reference_median_buy: float | None = None,
        reference_median_buyback: float | None = None,
    ) -> ValidationOutcome:
        baselines = self._compute_daily_baselines(records)
        peer_pool_by_date: dict[str, list[GoldPriceRecord]] = defaultdict(list)
        for r in records:
            if r.granularity == Granularity.DAILY:
                peer_pool_by_date[r.price_date].append(r)

        valid: list[GoldPriceRecord] = []
        quarantined: list[QuarantineRecord] = []
        market_shocks: list[dict[str, Any]] = []

        for rec in records:
            anomaly_rule: str | None = None
            anomaly_reason: str | None = None

            if rec.granularity == Granularity.DAILY:
                med_buy, med_buyback = baselines.get(rec.price_date, (None, None))
                eff_buy_med = reference_median_buy if reference_median_buy is not None else med_buy
                eff_buyback_med = reference_median_buyback if reference_median_buyback is not None else med_buyback

                if eff_buy_med is not None and rec.price_per_gram_buy_idr is not None:
                    reason = self._check_median_deviation(
                        rec, "price_per_gram_buy_idr", rec.price_per_gram_buy_idr, eff_buy_med
                    )
                    if reason is not None:
                        anomaly_rule = "ANOMALY_CROSS_COMPETITOR_MEDIAN"
                        anomaly_reason = reason

                if (
                    anomaly_rule is None
                    and eff_buyback_med is not None
                    and rec.price_per_gram_buyback_idr is not None
                ):
                    reason = self._check_median_deviation(
                        rec, "price_per_gram_buyback_idr", rec.price_per_gram_buyback_idr, eff_buyback_med
                    )
                    if reason is not None:
                        anomaly_rule = "ANOMALY_CROSS_COMPETITOR_MEDIAN"
                        anomaly_reason = reason

            if anomaly_rule is None and previous_prices is not None:
                prev = previous_prices.get(rec.product_key)
                if prev is not None:
                    dod_reason, shock_event = self._evaluate_dod_with_peer_confirmation(
                        rec, prev, peer_pool_by_date
                    )
                    if dod_reason is not None:
                        anomaly_rule = "ANOMALY_DOD_DEVIATION"
                        anomaly_reason = dod_reason
                    elif shock_event is not None:
                        market_shocks.append(shock_event)

            if anomaly_rule is not None and anomaly_reason is not None:
                quarantined.append(
                    QuarantineRecord(
                        source_id=rec.source_id,
                        price_date=rec.price_date,
                        quarantined_at_utc=now_utc_iso(),
                        rule_code=anomaly_rule,
                        reason=anomaly_reason,
                        raw_record=rec.model_dump(mode="json"),
                    )
                )
            else:
                valid.append(rec)

        return ValidationOutcome(valid=valid, quarantined=quarantined, market_shocks=market_shocks)

    def check_backfill_chronological(
        self,
        records: Sequence[GoldPriceRecord],
        *,
        peer_records: Sequence[GoldPriceRecord] | None = None,
    ) -> ValidationOutcome:
        """Chronological backfill guard with peer-confirmed MARKET_SHOCK_ACCEPTED (anti-deadlock)."""
        daily_records = sorted(
            [r for r in records if r.granularity == Granularity.DAILY],
            key=lambda r: (r.price_date, r.source_id, r.brand, r.series, r.weight_gram),
        )
        non_daily_records = [r for r in records if r.granularity != Granularity.DAILY]

        peer_pool_by_date: dict[str, list[GoldPriceRecord]] = defaultdict(list)
        for r in daily_records:
            peer_pool_by_date[r.price_date].append(r)
        if peer_records:
            for r in peer_records:
                if r.granularity == Granularity.DAILY:
                    peer_pool_by_date[r.price_date].append(r)

        baselines = self._compute_daily_baselines(daily_records, min_sources_override=2)
        prev_by_product: dict[tuple[str, str, str, float], GoldPriceRecord] = {}

        valid: list[GoldPriceRecord] = list(non_daily_records)
        quarantined: list[QuarantineRecord] = []
        market_shocks: list[dict[str, Any]] = []

        for rec in daily_records:
            anomaly_rule: str | None = None
            anomaly_reason: str | None = None

            med_buy, med_buyback = baselines.get(rec.price_date, (None, None))
            if med_buy is not None and rec.price_per_gram_buy_idr is not None:
                reason = self._check_median_deviation(
                    rec, "price_per_gram_buy_idr", rec.price_per_gram_buy_idr, med_buy
                )
                if reason is not None:
                    anomaly_rule = "ANOMALY_CROSS_COMPETITOR_MEDIAN"
                    anomaly_reason = reason

            if anomaly_rule is None and med_buyback is not None and rec.price_per_gram_buyback_idr is not None:
                reason = self._check_median_deviation(
                    rec, "price_per_gram_buyback_idr", rec.price_per_gram_buyback_idr, med_buyback
                )
                if reason is not None:
                    anomaly_rule = "ANOMALY_CROSS_COMPETITOR_MEDIAN"
                    anomaly_reason = reason

            if anomaly_rule is None:
                prev = prev_by_product.get(rec.product_key)
                if prev is not None:
                    dod_reason, shock_event = self._evaluate_dod_with_peer_confirmation(
                        rec, prev, peer_pool_by_date
                    )
                    if dod_reason is not None:
                        anomaly_rule = "ANOMALY_DOD_DEVIATION"
                        anomaly_reason = dod_reason
                    elif shock_event is not None:
                        market_shocks.append(shock_event)

            if anomaly_rule is not None and anomaly_reason is not None:
                quarantined.append(
                    QuarantineRecord(
                        source_id=rec.source_id,
                        price_date=rec.price_date,
                        quarantined_at_utc=now_utc_iso(),
                        rule_code=anomaly_rule,
                        reason=anomaly_reason,
                        raw_record=rec.model_dump(mode="json"),
                    )
                )
            else:
                valid.append(rec)
                prev_by_product[rec.product_key] = rec

        return ValidationOutcome(valid=valid, quarantined=quarantined, market_shocks=market_shocks)
