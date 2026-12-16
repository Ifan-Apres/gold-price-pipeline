import argparse
from collections import defaultdict
from pathlib import Path
import sys
import uuid

from src.core.config import PipelineSettings, load_settings, now_utc_iso, today_jakarta_str
from src.core.logging_utils import get_logger
from src.core.models import GoldPriceRecord, QuarantineRecord, ScrapeResult, ScrapeStatus
from src.core.storage import StorageManager
from src.core.validation import AnomalyGuard, ValidationEngine
from src.reporting.dashboard import DashboardGenerator
from src.reporting.summary import SummaryGenerator
from src.sources.registry import SourceRegistry, build_default_registry


def execute_daily_pipeline(
    registry: SourceRegistry,
    storage: StorageManager,
    settings: PipelineSettings,
    *,
    price_date: str | None = None,
    selected_sources: list[str] | None = None,
    dry_run: bool = False,
) -> list[ScrapeResult]:
    target_date = price_date or today_jakarta_str()
    run_id = f"daily_{target_date}_{uuid.uuid4().hex[:8]}"
    logger = get_logger("pipeline.daily", level=settings.log_level)

    if selected_sources:
        adapters = []
        for sid in selected_sources:
            if registry.has(sid):
                adapters.append(registry.get(sid))
            else:
                raise KeyError(f"Requested source '{sid}' is not registered")
    else:
        adapters = registry.list_registered()

    validator = ValidationEngine()
    raw_results: list[ScrapeResult] = []
    all_valid: list[GoldPriceRecord] = []

    for adapter in adapters:
        try:
            res = adapter.run_daily(price_date=target_date, validator=validator)
        except Exception as exc:
            logger.error(
                "Unhandled adapter failure caught by pipeline isolator",
                extra={"source_id": adapter.source_id, "event": "adapter_crash", "error": str(exc)},
            )
            res = ScrapeResult(
                source_id=adapter.source_id,
                status=ScrapeStatus.FAILED,
                price_date=target_date,
                executed_at_utc=now_utc_iso(),
                fetch_strategy=adapter.fetch_strategy,
                error=f"{type(exc).__name__}: {exc}",
            )
        raw_results.append(res)
        all_valid.extend(res.records)

    guard = AnomalyGuard(
        median_deviation_pct=settings.anomaly_median_deviation_pct,
        dod_deviation_pct=settings.anomaly_dod_deviation_pct,
    )
    previous_prices = storage.get_previous_valid_prices(target_date)
    anomaly_outcome = guard.check_batch(all_valid, previous_prices=previous_prices)

    valid_by_source: dict[str, list[GoldPriceRecord]] = defaultdict(list)
    for rec in anomaly_outcome.valid:
        valid_by_source[rec.source_id].append(rec)

    quarantined_by_source: dict[str, list[QuarantineRecord]] = defaultdict(list)
    for q in anomaly_outcome.quarantined:
        quarantined_by_source[q.source_id].append(q)

    final_results: list[ScrapeResult] = []
    for res in raw_results:
        if res.status in (
            ScrapeStatus.DISABLED_WAF_BLOCKED,
            ScrapeStatus.DEFERRED_ORIGIN_DOWN,
            ScrapeStatus.FAILED,
        ):
            final_results.append(res)
            continue

        post_valid = valid_by_source.get(res.source_id, [])
        combined_quarantined = list(res.quarantined) + quarantined_by_source.get(res.source_id, [])

        if not post_valid and combined_quarantined:
            new_status = ScrapeStatus.ANOMALY_QUARANTINED
            new_error = f"All {len(combined_quarantined)} records quarantined"
        elif post_valid and combined_quarantined:
            new_status = ScrapeStatus.PARTIAL
            new_error = f"{len(combined_quarantined)} records quarantined"
        elif post_valid:
            new_status = ScrapeStatus.OK
            new_error = None
        else:
            new_status = ScrapeStatus.FAILED
            new_error = res.error or "No valid records remaining"

        final_results.append(
            res.model_copy(
                update={
                    "status": new_status,
                    "records": post_valid,
                    "quarantined": combined_quarantined,
                    "error": new_error,
                }
            )
        )

    if not dry_run:
        has_any_valid = False
        for res in final_results:
            storage.persist_scrape_result(run_id, "daily", res)
            if res.records:
                has_any_valid = True
        if has_any_valid or storage.load_all_records():
            storage.export_clean_datasets()

    summary = SummaryGenerator().generate(
        price_date=target_date,
        results=final_results,
        storage=storage,
        reports_dir=settings.reports_dir,
        write_files=not dry_run,
    )

    if not dry_run:
        DashboardGenerator().generate(
            summary=summary,
            parquet_path=settings.parquet_path,
            output_path=settings.reports_dir / "index.html",
        )

    logger.info(
        "Daily pipeline finished",
        extra={
            "event": "daily_complete",
            "valid_count": sum(len(r.records) for r in final_results),
            "quarantined_count": sum(len(r.quarantined) for r in final_results),
        },
    )
    return final_results


def print_health_matrix(results: list[ScrapeResult], price_date: str, dry_run: bool) -> None:
    mode = "DRY-RUN" if dry_run else "PERSISTED"
    print(f"\n=== Scraper Health Matrix ({price_date} WIB | {mode}) ===")
    print(f"{'source_id':<16} | {'status':<22} | {'valid':>5} | {'quar':>5} | {'latency_ms':>10} | notes")
    print("-" * 92)
    for r in results:
        note = (r.error or "-")[:60]
        print(
            f"{r.source_id:<16} | {r.status.value:<22} | {len(r.records):>5} | "
            f"{len(r.quarantined):>5} | {r.latency_ms:>10.2f} | {note}"
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run daily gold price competitor scraping pipeline.")
    parser.add_argument("--sources", type=str, default=None, help="Comma-separated source_ids to run.")
    parser.add_argument("--date", type=str, default=None, help="Target business date (YYYY-MM-DD, WIB).")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override data directory.")
    parser.add_argument("--dry-run", action="store_true", help="Run without writing DB/Parquet/CSV.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = load_settings(data_dir_override=args.data_dir)
    storage = StorageManager(
        sqlite_path=settings.sqlite_db_path,
        parquet_path=settings.parquet_path,
        csv_path=settings.csv_path,
        quarantine_dir=settings.quarantine_dir,
    )
    registry = build_default_registry(settings)
    selected = [s.strip() for s in args.sources.split(",") if s.strip()] if args.sources else None
    target_date = args.date or today_jakarta_str()

    results = execute_daily_pipeline(
        registry,
        storage,
        settings,
        price_date=target_date,
        selected_sources=selected,
        dry_run=args.dry_run,
    )
    print_health_matrix(results, target_date, args.dry_run)

    failed_active = [r for r in results if r.status == ScrapeStatus.FAILED]
    return 1 if failed_active and len(failed_active) == len(results) else 0


if __name__ == "__main__":
    sys.exit(main())
