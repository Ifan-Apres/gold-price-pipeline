import argparse
from datetime import date
from pathlib import Path
import sys
import uuid

from src.core.config import PipelineSettings, load_settings, now_utc_iso, today_jakarta_str
from src.core.logging_utils import get_logger
from src.core.models import ScrapeResult, ScrapeStatus
from src.core.storage import StorageManager
from src.core.validation import AnomalyGuard, ValidationEngine
from src.sources.registry import SourceRegistry, build_default_registry


def _validate_date_range(start_date: str, end_date: str) -> None:
    d_start = date.fromisoformat(start_date)
    d_end = date.fromisoformat(end_date)
    if d_start > d_end:
        raise ValueError(f"start_date ({start_date}) must be <= end_date ({end_date})")


def execute_backfill_pipeline(
    registry: SourceRegistry,
    storage: StorageManager,
    settings: PipelineSettings,
    *,
    source_id: str,
    start_date: str,
    end_date: str | None = None,
    dry_run: bool = False,
) -> ScrapeResult:
    resolved_end = end_date or today_jakarta_str()
    _validate_date_range(start_date, resolved_end)

    logger = get_logger("pipeline.backfill", source_id=source_id, level=settings.log_level)
    run_id = f"backfill_{source_id}_{start_date}_{resolved_end}_{uuid.uuid4().hex[:8]}"

    if not registry.has(source_id):
        return ScrapeResult(
            source_id=source_id.strip().lower(),
            status=ScrapeStatus.FAILED,
            price_date=resolved_end,
            executed_at_utc=now_utc_iso(),
            error=f"Source '{source_id}' is not registered",
            metadata={"start_date": start_date, "end_date": resolved_end},
        )

    adapter = registry.get(source_id)
    result = adapter.run_backfill(
        start_date=start_date,
        end_date=resolved_end,
        validator=ValidationEngine(),
    )

    if result.records and result.status in (ScrapeStatus.OK, ScrapeStatus.PARTIAL):
        guard = AnomalyGuard(
            median_deviation_pct=settings.anomaly_median_deviation_pct,
            dod_deviation_pct=settings.anomaly_dod_deviation_pct,
        )
        peer_records = storage.load_peer_records_for_dates(source_id, start_date, resolved_end)
        outcome = guard.check_backfill_chronological(result.records, peer_records=peer_records)
        combined_quarantined = list(result.quarantined) + list(outcome.quarantined)
        if not outcome.valid and combined_quarantined:
            new_status = ScrapeStatus.ANOMALY_QUARANTINED
            new_error = f"All {len(combined_quarantined)} backfill records quarantined"
        elif outcome.valid and combined_quarantined:
            new_status = ScrapeStatus.PARTIAL
            new_error = f"{len(combined_quarantined)} backfill records quarantined"
        else:
            new_status = result.status
            new_error = result.error

        updated_meta = dict(result.metadata)
        updated_meta["market_shocks_accepted"] = len(outcome.market_shocks)
        result = result.model_copy(
            update={
                "status": new_status,
                "records": outcome.valid,
                "quarantined": combined_quarantined,
                "error": new_error,
                "metadata": updated_meta,
            }
        )

    if not dry_run:
        storage.persist_scrape_result(run_id, "backfill", result)
        if result.records:
            storage.export_clean_datasets()

    logger.info(
        "Backfill pipeline finished",
        extra={
            "event": "backfill_complete",
            "status": result.status.value,
            "valid_count": len(result.records),
            "quarantined_count": len(result.quarantined),
            "latency_ms": result.latency_ms,
        },
    )
    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run historical backfill for a supported gold price source.")
    parser.add_argument("--source", required=True, type=str, help="Source ID (e.g., treasury, pegadaian).")
    parser.add_argument("--start", required=True, type=str, help="Start date (YYYY-MM-DD, WIB).")
    parser.add_argument("--end", default=None, type=str, help="End date (YYYY-MM-DD, WIB; defaults to today).")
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

    result = execute_backfill_pipeline(
        registry,
        storage,
        settings,
        source_id=args.source,
        start_date=args.start,
        end_date=args.end,
        dry_run=args.dry_run,
    )
    print(
        f"Backfill [{result.source_id}] status={result.status.value} "
        f"valid={len(result.records)} quarantined={len(result.quarantined)} "
        f"latency_ms={result.latency_ms:.2f} error={result.error or '-'}"
    )
    return 0 if result.status in (ScrapeStatus.OK, ScrapeStatus.PARTIAL) else 1


if __name__ == "__main__":
    sys.exit(main())
