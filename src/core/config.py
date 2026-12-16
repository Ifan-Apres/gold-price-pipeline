from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from pydantic import BaseModel, Field


def _load_jakarta_tz() -> timezone | ZoneInfo:
    try:
        return ZoneInfo("Asia/Jakarta")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=7))


JAKARTA_TZ = _load_jakarta_tz()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_utc_iso() -> str:
    return now_utc().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today_jakarta_str(dt: datetime | None = None) -> str:
    ref = dt if dt is not None else now_utc()
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    return ref.astimezone(JAKARTA_TZ).strftime("%Y-%m-%d")


class PipelineSettings(BaseModel):
    data_dir: Path = Field(default=Path("data"))
    reports_dir: Path = Field(default=Path("reports"))
    sqlite_db_path: Path = Field(default=Path("data/gold_prices.db"))
    parquet_path: Path = Field(default=Path("data/gold_prices.parquet"))
    csv_path: Path = Field(default=Path("data/gold_prices.csv"))
    quarantine_dir: Path = Field(default=Path("data/quarantine"))
    http_timeout_seconds: float = Field(default=20.0, gt=0)
    http_max_retries: int = Field(default=3, ge=1)
    http_polite_delay_seconds: float = Field(default=0.5, ge=0)
    anomaly_median_deviation_pct: float = Field(default=0.15, gt=0)
    anomaly_dod_deviation_pct: float = Field(default=0.10, gt=0)
    log_level: str = Field(default="INFO")
    alert_telegram_bot_token: str = Field(default="")
    alert_telegram_chat_id: str = Field(default="")
    alert_slack_webhook_url: str = Field(default="")


def load_settings(data_dir_override: Path | None = None) -> PipelineSettings:
    load_dotenv(override=False)

    data_dir = Path(data_dir_override) if data_dir_override is not None else Path(os.getenv("DATA_DIR", "data"))
    if data_dir_override is not None:
        sqlite_db_path = data_dir / "gold_prices.db"
        parquet_path = data_dir / "gold_prices.parquet"
        csv_path = data_dir / "gold_prices.csv"
        quarantine_dir = data_dir / "quarantine"
    else:
        sqlite_db_path = Path(os.getenv("SQLITE_DB_PATH", str(data_dir / "gold_prices.db")))
        parquet_path = Path(os.getenv("PARQUET_PATH", str(data_dir / "gold_prices.parquet")))
        csv_path = Path(os.getenv("CSV_PATH", str(data_dir / "gold_prices.csv")))
        quarantine_dir = Path(os.getenv("QUARANTINE_DIR", str(data_dir / "quarantine")))

    return PipelineSettings(
        data_dir=data_dir,
        reports_dir=Path(os.getenv("REPORTS_DIR", "reports")),
        sqlite_db_path=sqlite_db_path,
        parquet_path=parquet_path,
        csv_path=csv_path,
        quarantine_dir=quarantine_dir,
        http_timeout_seconds=float(os.getenv("HTTP_TIMEOUT_SECONDS", "20")),
        http_max_retries=int(os.getenv("HTTP_MAX_RETRIES", "3")),
        http_polite_delay_seconds=float(os.getenv("HTTP_POLITE_DELAY_SECONDS", "0.5")),
        anomaly_median_deviation_pct=float(os.getenv("ANOMALY_MEDIAN_DEVIATION_PCT", "0.15")),
        anomaly_dod_deviation_pct=float(os.getenv("ANOMALY_DOD_DEVIATION_PCT", "0.10")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        alert_telegram_bot_token=os.getenv("ALERT_TELEGRAM_BOT_TOKEN", ""),
        alert_telegram_chat_id=os.getenv("ALERT_TELEGRAM_CHAT_ID", ""),
        alert_slack_webhook_url=os.getenv("ALERT_SLACK_WEBHOOK_URL", ""),
    )
