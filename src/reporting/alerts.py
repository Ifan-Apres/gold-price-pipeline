import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

import httpx

from src.core.logging_utils import get_logger
from src.core.models import ScrapeStatus

ALERTABLE_STATUSES = frozenset({ScrapeStatus.FAILED.value, ScrapeStatus.ANOMALY_QUARANTINED.value})


def evaluate_alerts(summary: dict[str, Any]) -> list[dict[str, Any]]:
    """Return ONLY active sources in FAILED or ANOMALY_QUARANTINED state."""
    return [
        entry
        for entry in summary.get("health_matrix", [])
        if entry.get("status") in ALERTABLE_STATUSES
    ]


def format_alert_markdown(price_date: str, alerts: list[dict[str, Any]]) -> str:
    lines = [
        f"## Gold Price Pipeline Alert — {price_date} (WIB)",
        "",
        f"Detected **{len(alerts)}** active source(s) requiring attention:",
        "",
        "| `source_id` | Status | Valid | Quarantined | Error |",
        "| :--- | :--- | :---: | :---: | :--- |",
    ]
    for item in alerts:
        lines.append(
            f"| `{item.get('source_id')}` | `{item.get('status')}` | "
            f"{item.get('valid_count', 0)} | {item.get('quarantined_count', 0)} | "
            f"{item.get('error') or '-'} |"
        )
    lines.append("")
    return "\n".join(lines)


def dispatch_webhook_alerts(
    message_text: str,
    *,
    webhook_url: str = "",
    telegram_token: str = "",
    telegram_chat_id: str = "",
    client: httpx.Client | None = None,
) -> list[str]:
    """Send optional Slack/generic webhook and/or Telegram notifications when configured."""
    logger = get_logger("reporting.alerts")
    dispatched: list[str] = []
    owns_client = client is None
    http = client or httpx.Client(timeout=15.0)

    try:
        if webhook_url:
            resp = http.post(webhook_url, json={"text": message_text})
            resp.raise_for_status()
            dispatched.append("webhook")
            logger.info("Sent webhook alert", extra={"event": "alert_webhook_sent"})

        if telegram_token and telegram_chat_id:
            tg_url = f"https://api.telegram.org/bot{telegram_token}/sendMessage"
            resp = http.post(
                tg_url,
                json={"chat_id": telegram_chat_id, "text": message_text[:4000]},
            )
            resp.raise_for_status()
            dispatched.append("telegram")
            logger.info("Sent Telegram alert", extra={"event": "alert_telegram_sent"})
    finally:
        if owns_client:
            http.close()

    return dispatched


def _set_github_output(key: str, value: str) -> None:
    gh_out = os.getenv("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate summary alerts and optionally dispatch webhooks.")
    parser.add_argument("--summary", type=Path, default=Path("reports/latest_summary.json"))
    parser.add_argument("--output-md", type=Path, default=None)
    args = parser.parse_args(argv)

    if not args.summary.exists():
        _set_github_output("alert_triggered", "false")
        return 0

    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    alerts = evaluate_alerts(summary)
    if not alerts:
        _set_github_output("alert_triggered", "false")
        print("No active scraper failures or quarantine anomalies.")
        return 0

    alert_md = format_alert_markdown(summary.get("price_date", "unknown"), alerts)
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(alert_md, encoding="utf-8")

    webhook_url = os.getenv("ALERT_WEBHOOK_URL") or os.getenv("ALERT_SLACK_WEBHOOK_URL", "")
    tg_token = os.getenv("ALERT_TELEGRAM_BOT_TOKEN", "")
    tg_chat = os.getenv("ALERT_TELEGRAM_CHAT_ID", "")

    if webhook_url or (tg_token and tg_chat):
        try:
            dispatch_webhook_alerts(
                alert_md,
                webhook_url=webhook_url,
                telegram_token=tg_token,
                telegram_chat_id=tg_chat,
            )
        except Exception as exc:
            print(f"Webhook dispatch error (non-fatal): {exc}", file=sys.stderr)

    _set_github_output("alert_triggered", "true")
    _set_github_output("alert_count", str(len(alerts)))
    print(alert_md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
