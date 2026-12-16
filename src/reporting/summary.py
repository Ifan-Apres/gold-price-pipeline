import json
import os
from pathlib import Path
import statistics
from typing import Any, Mapping, Sequence

from src.core.config import now_utc_iso
from src.core.models import (
    GoldPriceRecord,
    Granularity,
    ProductType,
    ScrapeResult,
    ScrapeStatus,
)
from src.core.storage import StorageManager

PHYSICAL_REGULAR_SERIES = frozenset({"REGULER", "GOLD", "CERTICARD", "TAHUN_2026"})
MAIN_BRANDS = ("ANTAM", "UBS", "GALERI_24")
ALERTABLE_STATUSES = frozenset({ScrapeStatus.FAILED.value, ScrapeStatus.ANOMALY_QUARANTINED.value})


def _fmt_idr(val: float | int | None) -> str:
    if val is None:
        return "-"
    return f"Rp {round(val):,}".replace(",", ".")


def _fmt_signed_idr(val: float | int | None) -> str:
    if val is None:
        return "N/A"
    rounded = round(val)
    sign = "+" if rounded > 0 else ("-" if rounded < 0 else "")
    return f"{sign}Rp {abs(rounded):,}".replace(",", ".")


def _fmt_pct(val: float | None, *, signed: bool = False) -> str:
    if val is None:
        return "N/A" if signed else "-"
    prefix = "+" if signed and val > 0 else ""
    return f"{prefix}{val:.2f}%"


def _is_digital_segment(rec: GoldPriceRecord) -> bool:
    if rec.product_type == ProductType.DIGITAL_GOLD:
        return True
    return rec.source_id == "indogold" and rec.brand == "INDOGOLD" and rec.weight_gram == 1.0


def _is_physical_1g_regular(rec: GoldPriceRecord) -> bool:
    if _is_digital_segment(rec):
        return False
    return (
        rec.product_type == ProductType.PHYSICAL_BAR
        and rec.weight_gram == 1.0
        and rec.series in PHYSICAL_REGULAR_SERIES
    )


class SummaryGenerator:
    """Generates daily competitor benchmarks, brand comparisons, DoD moves, and Health Matrix."""

    @staticmethod
    def _build_benchmark_entry(
        rec: GoldPriceRecord,
        previous_prices: Mapping[tuple[str, str, str, float], GoldPriceRecord],
    ) -> dict[str, Any]:
        buy_pg = rec.price_per_gram_buy_idr
        buyback_pg = rec.price_per_gram_buyback_idr
        spread_pg = (
            round(buy_pg - buyback_pg, 2)
            if buy_pg is not None and buyback_pg is not None
            else None
        )
        spread_pct = (
            round((spread_pg / buy_pg) * 100.0, 4)
            if spread_pg is not None and buy_pg is not None and buy_pg > 0
            else None
        )

        prev = previous_prices.get(rec.product_key)
        dod_buy_idr: float | None = None
        dod_buy_pct: float | None = None
        dod_buyback_idr: float | None = None
        dod_buyback_pct: float | None = None
        prev_date: str | None = prev.price_date if prev else None

        if prev is not None:
            if buy_pg is not None and prev.price_per_gram_buy_idr is not None and prev.price_per_gram_buy_idr > 0:
                dod_buy_idr = round(buy_pg - prev.price_per_gram_buy_idr, 2)
                dod_buy_pct = round((dod_buy_idr / prev.price_per_gram_buy_idr) * 100.0, 2)
            if (
                buyback_pg is not None
                and prev.price_per_gram_buyback_idr is not None
                and prev.price_per_gram_buyback_idr > 0
            ):
                dod_buyback_idr = round(buyback_pg - prev.price_per_gram_buyback_idr, 2)
                dod_buyback_pct = round((dod_buyback_idr / prev.price_per_gram_buyback_idr) * 100.0, 2)

        return {
            "source_id": rec.source_id,
            "product_type": rec.product_type.value,
            "brand": rec.brand,
            "series": rec.series,
            "weight_gram": rec.weight_gram,
            "price_per_gram_buy_idr": buy_pg,
            "price_per_gram_buyback_idr": buyback_pg,
            "spread_per_gram_idr": spread_pg,
            "spread_pct": spread_pct,
            "prev_date": prev_date,
            "dod_buy_idr": dod_buy_idr,
            "dod_buy_pct": dod_buy_pct,
            "dod_buyback_idr": dod_buyback_idr,
            "dod_buyback_pct": dod_buyback_pct,
        }

    @staticmethod
    def _compute_segment_highlights(items: list[dict[str, Any]]) -> dict[str, Any]:
        with_buy = [i for i in items if i["price_per_gram_buy_idr"] is not None]
        with_buyback = [i for i in items if i["price_per_gram_buyback_idr"] is not None]
        with_spread = [i for i in items if i["spread_per_gram_idr"] is not None]

        lowest_buy = min(with_buy, key=lambda x: x["price_per_gram_buy_idr"]) if with_buy else None
        highest_buyback = max(with_buyback, key=lambda x: x["price_per_gram_buyback_idr"]) if with_buyback else None
        narrowest_spread = min(with_spread, key=lambda x: x["spread_per_gram_idr"]) if with_spread else None
        widest_spread = max(with_spread, key=lambda x: x["spread_per_gram_idr"]) if with_spread else None

        med_buy = (
            round(statistics.median([i["price_per_gram_buy_idr"] for i in with_buy]), 2)
            if with_buy
            else None
        )
        med_buyback = (
            round(statistics.median([i["price_per_gram_buyback_idr"] for i in with_buyback]), 2)
            if with_buyback
            else None
        )

        def _brief(item: dict[str, Any] | None) -> dict[str, Any] | None:
            if item is None:
                return None
            return {
                "source_id": item["source_id"],
                "brand": item["brand"],
                "series": item["series"],
                "price_per_gram_buy_idr": item["price_per_gram_buy_idr"],
                "price_per_gram_buyback_idr": item["price_per_gram_buyback_idr"],
                "spread_per_gram_idr": item["spread_per_gram_idr"],
                "spread_pct": item["spread_pct"],
            }

        return {
            "count": len(items),
            "median_buy_per_gram_idr": med_buy,
            "median_buyback_per_gram_idr": med_buyback,
            "lowest_buy": _brief(lowest_buy),
            "highest_buyback": _brief(highest_buyback),
            "narrowest_spread_per_gram": _brief(narrowest_spread),
            "widest_spread_per_gram": _brief(widest_spread),
        }

    def _build_brand_comparison(
        self,
        daily_records: Sequence[GoldPriceRecord],
    ) -> dict[str, Any]:
        comparison: dict[str, Any] = {}
        for brand in MAIN_BRANDS:
            rows = [
                r
                for r in daily_records
                if r.brand == brand
                and r.product_type == ProductType.PHYSICAL_BAR
                and r.weight_gram == 1.0
                and r.series in PHYSICAL_REGULAR_SERIES
            ]
            buy_vals = [r.price_per_gram_buy_idr for r in rows if r.price_per_gram_buy_idr is not None]
            buyback_vals = [r.price_per_gram_buyback_idr for r in rows if r.price_per_gram_buyback_idr is not None]
            med_buy = round(statistics.median(buy_vals), 2) if buy_vals else None
            med_buyback = round(statistics.median(buyback_vals), 2) if buyback_vals else None

            entries: list[dict[str, Any]] = []
            for r in sorted(rows, key=lambda x: (x.price_per_gram_buy_idr or float("inf"), x.source_id)):
                buy_pg = r.price_per_gram_buy_idr
                buyback_pg = r.price_per_gram_buyback_idr
                spread_pg = (
                    round(buy_pg - buyback_pg, 2)
                    if buy_pg is not None and buyback_pg is not None
                    else None
                )
                spread_pct = (
                    round((spread_pg / buy_pg) * 100.0, 4)
                    if spread_pg is not None and buy_pg is not None and buy_pg > 0
                    else None
                )
                diff_buy = round(buy_pg - med_buy, 2) if (buy_pg is not None and med_buy is not None) else None
                diff_buy_pct = (
                    round((diff_buy / med_buy) * 100.0, 2)
                    if (diff_buy is not None and med_buy is not None and med_buy > 0)
                    else None
                )
                entries.append(
                    {
                        "source_id": r.source_id,
                        "brand": r.brand,
                        "series": r.series,
                        "price_per_gram_buy_idr": buy_pg,
                        "price_per_gram_buyback_idr": buyback_pg,
                        "spread_per_gram_idr": spread_pg,
                        "spread_pct": spread_pct,
                        "diff_vs_median_buy_idr": diff_buy,
                        "diff_vs_median_buy_pct": diff_buy_pct,
                    }
                )

            comparison[brand] = {
                "brand_median_buy_per_gram_idr": med_buy,
                "brand_median_buyback_per_gram_idr": med_buyback,
                "distributors": entries,
            }
        return comparison

    def generate(
        self,
        *,
        price_date: str,
        results: Sequence[ScrapeResult],
        storage: StorageManager,
        reports_dir: Path,
        write_files: bool = True,
    ) -> dict[str, Any]:
        daily_records = storage.load_records_by_date(price_date, granularity=Granularity.DAILY)
        if not daily_records:
            daily_records = [
                rec
                for res in results
                for rec in res.records
                if res.price_date == price_date and rec.granularity == Granularity.DAILY
            ]

        previous_prices = storage.get_previous_valid_prices(price_date, granularity=Granularity.DAILY)

        digital_items = [
            self._build_benchmark_entry(r, previous_prices)
            for r in daily_records
            if _is_digital_segment(r)
        ]
        digital_items.sort(key=lambda x: (x["price_per_gram_buy_idr"] or float("inf"), x["source_id"]))

        physical_items = [
            self._build_benchmark_entry(r, previous_prices)
            for r in daily_records
            if _is_physical_1g_regular(r)
        ]
        physical_items.sort(key=lambda x: (x["price_per_gram_buy_idr"] or float("inf"), x["source_id"], x["brand"]))

        dod_rows: list[dict[str, Any]] = []
        for seg_name, seg_items in (("digital_gold", digital_items), ("physical_1g_regular", physical_items)):
            for item in seg_items:
                dod_rows.append({"segment": seg_name, **item})

        health_matrix: list[dict[str, Any]] = []
        alert_sources: list[dict[str, Any]] = []
        for res in results:
            row = {
                "source_id": res.source_id,
                "status": res.status.value,
                "valid_count": len(res.records),
                "quarantined_count": len(res.quarantined),
                "latency_ms": res.latency_ms,
                "fetch_strategy": res.fetch_strategy.value if res.fetch_strategy else None,
                "error": res.error,
                "metadata": res.metadata,
            }
            health_matrix.append(row)
            if res.status.value in ALERTABLE_STATUSES:
                alert_sources.append(row)

        source_ranges = storage.get_source_date_ranges()
        historical_notes = [
            "anekalogam: chart historis /getgoldrate berakhir pada 2026-06-19 (gap pasca Juni 2026 dipertahankan tanpa interpolasi).",
            "sampoernagold: seri historis sejak 2024-01-16 hanya memuat harga jual 1g (buyback=None, spread=None).",
            "lakuemas: backfill 1M di-deduplikasi ke daily; backfill 6M/1Y ditandai terpisah sebagai granularity=monthly.",
            "treasury: benchmark historis 5 tahun harian penuh; baris anomali upstream 2026-05-25 (PRICE_INVERSION) dikarantina.",
        ]

        summary: dict[str, Any] = {
            "price_date": price_date,
            "generated_at_utc": now_utc_iso(),
            "total_daily_records": len(daily_records),
            "digital_gold_benchmark": {
                "highlights": self._compute_segment_highlights(digital_items),
                "items": digital_items,
            },
            "physical_1g_benchmark": {
                "highlights": self._compute_segment_highlights(physical_items),
                "items": physical_items,
            },
            "brand_comparison": self._build_brand_comparison(daily_records),
            "dod_movements": dod_rows,
            "health_matrix": health_matrix,
            "alert_required": len(alert_sources) > 0,
            "alert_sources": alert_sources,
            "historical_coverage": source_ranges,
            "historical_coverage_notes": historical_notes,
        }

        if write_files:
            reports_dir = Path(reports_dir)
            reports_dir.mkdir(parents=True, exist_ok=True)
            md_text = self.render_markdown(summary)
            json_text = json.dumps(summary, indent=2, ensure_ascii=False, default=str)

            for fname, content in (
                (f"daily_summary_{price_date}.json", json_text),
                (f"daily_summary_{price_date}.md", md_text),
                ("latest_summary.json", json_text),
                ("latest_summary.md", md_text),
            ):
                target = reports_dir / fname
                tmp = target.with_suffix(target.suffix + ".tmp")
                tmp.write_text(content, encoding="utf-8")
                os.replace(tmp, target)

        return summary

    @staticmethod
    def _render_segment_highlights_md(title: str, hl: dict[str, Any]) -> list[str]:
        lines = [f"### {title} ({hl['count']} item)", ""]
        if hl["count"] == 0:
            lines.append("- *Tidak ada data valid untuk segmen ini.*")
            lines.append("")
            return lines

        lines.append(
            f"- **Median Pasar:** Beli `{_fmt_idr(hl['median_buy_per_gram_idr'])}/g` | "
            f"Buyback `{_fmt_idr(hl['median_buyback_per_gram_idr'])}/g`"
        )
        if hl["lowest_buy"]:
            lb = hl["lowest_buy"]
            lines.append(
                f"- **Beli Termurah:** `{lb['source_id']}` ({lb['brand']} / {lb['series']}) — "
                f"`{_fmt_idr(lb['price_per_gram_buy_idr'])}/g`"
            )
        if hl["highest_buyback"]:
            hb = hl["highest_buyback"]
            lines.append(
                f"- **Buyback Tertinggi:** `{hb['source_id']}` ({hb['brand']} / {hb['series']}) — "
                f"`{_fmt_idr(hb['price_per_gram_buyback_idr'])}/g`"
            )
        if hl["narrowest_spread_per_gram"]:
            ns = hl["narrowest_spread_per_gram"]
            lines.append(
                f"- **Spread/g Tersempit:** `{ns['source_id']}` ({ns['brand']} / {ns['series']}) — "
                f"`{_fmt_idr(ns['spread_per_gram_idr'])}/g` ({_fmt_pct(ns['spread_pct'])})"
            )
        if hl["widest_spread_per_gram"]:
            ws = hl["widest_spread_per_gram"]
            lines.append(
                f"- **Spread/g Terlebar:** `{ws['source_id']}` ({ws['brand']} / {ws['series']}) — "
                f"`{_fmt_idr(ws['spread_per_gram_idr'])}/g` ({_fmt_pct(ws['spread_pct'])})"
            )
        lines.append("")
        return lines

    @classmethod
    def render_markdown(cls, summary: dict[str, Any]) -> str:
        lines: list[str] = [
            f"# Daily Gold Price Competitor Summary — {summary['price_date']} (WIB)",
            "",
            f"- **Generated (UTC):** `{summary['generated_at_utc']}`",
            f"- **Total Daily Records:** `{summary['total_daily_records']}`",
            f"- **Alert Status:** `{'ACTION REQUIRED' if summary['alert_required'] else 'HEALTHY (NO ACTIVE FAILURES)'}`",
            "",
            "---",
            "",
            "## 1. Executive Snapshot & Benchmark 1 Gram (Apple-to-Apple)",
            "",
        ]

        dig = summary["digital_gold_benchmark"]
        lines.extend(cls._render_segment_highlights_md("Segmen A: Emas Digital / Tabungan", dig["highlights"]))
        lines.extend(
            [
                "| `source_id` | Brand / Series | Unit | Beli / g | Buyback / g | Spread / g | Spread % |",
                "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for item in dig["items"]:
            lines.append(
                f"| `{item['source_id']}` | {item['brand']} / {item['series']} | {item['weight_gram']}g | "
                f"{_fmt_idr(item['price_per_gram_buy_idr'])} | {_fmt_idr(item['price_per_gram_buyback_idr'])} | "
                f"{_fmt_idr(item['spread_per_gram_idr'])} | {_fmt_pct(item['spread_pct'])} |"
            )
        lines.append("")

        phy = summary["physical_1g_benchmark"]
        lines.extend(cls._render_segment_highlights_md("Segmen B: Emas Batangan Fisik 1g Reguler", phy["highlights"]))
        lines.extend(
            [
                "| `source_id` | Brand / Series | Beli / g | Buyback / g | Spread / g | Spread % |",
                "| :--- | :--- | :---: | :---: | :---: | :---: |",
            ]
        )
        for item in phy["items"]:
            lines.append(
                f"| `{item['source_id']}` | {item['brand']} / {item['series']} | "
                f"{_fmt_idr(item['price_per_gram_buy_idr'])} | {_fmt_idr(item['price_per_gram_buyback_idr'])} | "
                f"{_fmt_idr(item['spread_per_gram_idr'])} | {_fmt_pct(item['spread_pct'])} |"
            )
        lines.extend(["", "---", "", "## 2. Komparasi Brand Utama (1g Fisik Reguler)", ""])

        for brand in MAIN_BRANDS:
            bdata = summary["brand_comparison"][brand]
            lines.append(
                f"### Brand `{brand}` — Median Beli: `{_fmt_idr(bdata['brand_median_buy_per_gram_idr'])}/g` | "
                f"Median Buyback: `{_fmt_idr(bdata['brand_median_buyback_per_gram_idr'])}/g`"
            )
            lines.append("")
            lines.extend(
                [
                    "| Distributor (`source_id`) | Series | Beli / g | Selisih vs Median | Buyback / g | Spread / g | Spread % |",
                    "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
                ]
            )
            for d in bdata["distributors"]:
                diff_str = (
                    f"{_fmt_signed_idr(d['diff_vs_median_buy_idr'])} ({_fmt_pct(d['diff_vs_median_buy_pct'], signed=True)})"
                    if d["diff_vs_median_buy_idr"] is not None
                    else "N/A"
                )
                lines.append(
                    f"| `{d['source_id']}` | {d['series']} | {_fmt_idr(d['price_per_gram_buy_idr'])} | "
                    f"{diff_str} | {_fmt_idr(d['price_per_gram_buyback_idr'])} | "
                    f"{_fmt_idr(d['spread_per_gram_idr'])} | {_fmt_pct(d['spread_pct'])} |"
                )
            lines.append("")

        lines.extend(
            [
                "---",
                "",
                "## 3. Pergerakan Harian (Day-over-Day / DoD)",
                "",
                "| Segmen | `source_id` | Brand / Series | Tgl Pembanding | Beli / g | DoD Beli | Buyback / g | DoD Buyback |",
                "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for row in summary["dod_movements"]:
            dod_b = (
                f"{_fmt_signed_idr(row['dod_buy_idr'])} ({_fmt_pct(row['dod_buy_pct'], signed=True)})"
                if row["dod_buy_idr"] is not None
                else "N/A"
            )
            dod_bb = (
                f"{_fmt_signed_idr(row['dod_buyback_idr'])} ({_fmt_pct(row['dod_buyback_pct'], signed=True)})"
                if row["dod_buyback_idr"] is not None
                else "N/A"
            )
            lines.append(
                f"| {row['segment']} | `{row['source_id']}` | {row['brand']} / {row['series']} | "
                f"{row['prev_date'] or 'N/A'} | {_fmt_idr(row['price_per_gram_buy_idr'])} | {dod_b} | "
                f"{_fmt_idr(row['price_per_gram_buyback_idr'])} | {dod_bb} |"
            )

        lines.extend(
            [
                "",
                "---",
                "",
                "## 4. Scraper Health Matrix & Catatan Anomali",
                "",
                "| `source_id` | Status | Valid | Quarantined | Latency (ms) | Strategy | Catatan / Error |",
                "| :--- | :--- | :---: | :---: | :---: | :--- | :--- |",
            ]
        )
        for h in summary["health_matrix"]:
            lines.append(
                f"| `{h['source_id']}` | `{h['status']}` | {h['valid_count']} | {h['quarantined_count']} | "
                f"{h['latency_ms']:.2f} | `{h['fetch_strategy'] or '-'}` | {h['error'] or '-'} |"
            )

        lines.extend(["", "### Cakupan & Catatan Historis (Database)", ""])
        for note in summary.get("historical_coverage_notes", []):
            lines.append(f"- {note}")
        if summary.get("historical_coverage"):
            lines.extend(
                [
                    "",
                    "| `source_id` | Granularity | Rows | Min Date | Max Date |",
                    "| :--- | :--- | :---: | :---: | :---: |",
                ]
            )
            for cov in summary["historical_coverage"]:
                lines.append(
                    f"| `{cov['source_id']}` | `{cov['granularity']}` | {cov['row_count']} | "
                    f"{cov['min_date']} | {cov['max_date']} |"
                )

        lines.append("")
        return "\n".join(lines)
