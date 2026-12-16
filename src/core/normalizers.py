from datetime import datetime, timezone
import json
import math
import re
from typing import Any, Sequence

from bs4 import BeautifulSoup

from src.core.config import JAKARTA_TZ
from src.core.models import GoldPriceRecord, Granularity

_CURRENCY_CLEAN_RE = re.compile(r"(?:rp\.?|idr)", re.IGNORECASE)
_WEIGHT_NUM_RE = re.compile(r"(-?\d+(?:[.,]\d+)?)")
_ID_DECIMAL_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})*,\d{1,2}$|^-?\d+,\d{1,2}$")
_US_DECIMAL_RE = re.compile(r"^-?\d{1,3}(?:,\d{3})*\.\d{1,2}$|^-?\d+\.\d{1,2}$")
_DOT_THOUSANDS_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")
_COMMA_THOUSANDS_RE = re.compile(r"^-?\d{1,3}(?:,\d{3})+$")
_PLAIN_INT_RE = re.compile(r"^-?\d+$")

_NUXT_WRAPPER_TAGS = frozenset({"Reactive", "ShallowReactive", "Ref", "ShallowRef"})


def parse_idr_price(value: int | float | str | None, *, treat_zero_as_none: bool = False) -> int | None:
    """Parse IDR currency strings/numbers into int, returning None for empty or invalid values."""
    if value is None or isinstance(value, bool):
        return None

    parsed: int | None = None
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            return None
        parsed = int(round(value))
    elif isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        s = _CURRENCY_CLEAN_RE.sub("", s)
        s = re.sub(r"(?:,-|/-)$", "", s.strip())
        s = re.sub(r"\s+", "", s)
        if not s:
            return None

        if _PLAIN_INT_RE.match(s):
            parsed = int(s)
        elif _DOT_THOUSANDS_RE.match(s):
            parsed = int(s.replace(".", ""))
        elif _COMMA_THOUSANDS_RE.match(s):
            parsed = int(s.replace(",", ""))
        elif _ID_DECIMAL_RE.match(s):
            parsed = int(round(float(s.replace(".", "").replace(",", "."))))
        elif _US_DECIMAL_RE.match(s):
            parsed = int(round(float(s.replace(",", ""))))
        else:
            return None
    else:
        return None

    if treat_zero_as_none and parsed == 0:
        return None
    return parsed


def zero_to_none(value: int | float | str | None) -> int | None:
    """Convert legitimate zero (unavailable side, e.g. Galeri 24 sell-only/buyback-only) to None."""
    return parse_idr_price(value, treat_zero_as_none=True)


def parse_weight_gram(value: int | float | str | None) -> float | None:
    """Extract positive gram weight from strings like '0,5 gr', '1.06g', '0.01', or numbers."""
    if value is None or isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) and num > 0 else None

    if not isinstance(value, str):
        return None

    s = value.strip()
    if not s:
        return None

    match = _WEIGHT_NUM_RE.search(s)
    if not match:
        return None

    token = match.group(1)
    if "," in token and "." in token:
        # Handle 1.000,5 or 1,000.5
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        token = token.replace(",", ".")

    try:
        num = float(token)
    except ValueError:
        return None

    if re.search(r"(?:^|\d|\s)(?:kg|kilogram)s?\b", s, re.IGNORECASE):
        num *= 1000.0

    return num if math.isfinite(num) and num > 0 else None


def normalize_brand(raw_brand: str) -> str:
    cleaned = re.sub(r"[\s\-]+", "_", raw_brand.strip().upper())
    return re.sub(r"_+", "_", cleaned).strip("_")


def normalize_series(raw_series: str) -> str:
    cleaned = re.sub(r"[\s\-]+", "_", raw_series.strip().upper())
    return re.sub(r"_+", "_", cleaned).strip("_")


def extract_nuxt_data(html: str) -> Any:
    """Decode Nuxt 3 <script id='__NUXT_DATA__'> flat reference array into Python objects."""
    soup = BeautifulSoup(html, "html.parser")
    script = soup.find("script", attrs={"id": "__NUXT_DATA__"})
    if script is None or not script.string:
        raise ValueError("Missing <script id='__NUXT_DATA__'> payload in HTML")

    arr = json.loads(script.string)
    if not isinstance(arr, list) or not arr:
        raise ValueError("__NUXT_DATA__ payload is not a non-empty JSON list")

    def resolve(val: Any, visiting: set[int]) -> Any:
        if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str) and val[0] in _NUXT_WRAPPER_TAGS:
            target = val[1]
            if isinstance(target, int) and 0 <= target < len(arr):
                if target in visiting:
                    return None
                visiting.add(target)
                try:
                    return resolve(arr[target], visiting)
                finally:
                    visiting.remove(target)
            return resolve(target, visiting)

        if isinstance(val, dict):
            out: dict[str, Any] = {}
            for k, v in val.items():
                if isinstance(v, int) and 0 <= v < len(arr):
                    if v in visiting:
                        out[k] = None
                    else:
                        visiting.add(v)
                        try:
                            out[k] = resolve(arr[v], visiting)
                        finally:
                            visiting.remove(v)
                else:
                    out[k] = resolve(v, visiting)
            return out

        if isinstance(val, list):
            out_list: list[Any] = []
            for item in val:
                if isinstance(item, int) and 0 <= item < len(arr):
                    if item in visiting:
                        out_list.append(None)
                    else:
                        visiting.add(item)
                        try:
                            out_list.append(resolve(arr[item], visiting))
                        finally:
                            visiting.remove(item)
                else:
                    out_list.append(resolve(item, visiting))
            return out_list

        return val

    return resolve(arr[0], {0})


def normalize_jakarta_date(dt_or_ts: datetime | int | float | str) -> str:
    """Convert UNIX timestamp (s/ms), ISO string, or datetime to YYYY-MM-DD in Asia/Jakarta."""
    if isinstance(dt_or_ts, (int, float)):
        ts = float(dt_or_ts)
        if ts > 1e12:
            ts /= 1000.0
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        return dt.astimezone(JAKARTA_TZ).strftime("%Y-%m-%d")

    if isinstance(dt_or_ts, datetime):
        dt = dt_or_ts if dt_or_ts.tzinfo is not None else dt_or_ts.replace(tzinfo=timezone.utc)
        return dt.astimezone(JAKARTA_TZ).strftime("%Y-%m-%d")

    if isinstance(dt_or_ts, str):
        raw = dt_or_ts.strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
            return raw
        iso_candidate = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=JAKARTA_TZ)
        return dt.astimezone(JAKARTA_TZ).strftime("%Y-%m-%d")

    raise TypeError(f"Unsupported timestamp type: {type(dt_or_ts)!r}")


def deduplicate_intraday_to_daily(records: Sequence[GoldPriceRecord]) -> list[GoldPriceRecord]:
    """Keep the last intraday observation per WIB date & product, tagged as Granularity.DAILY."""
    latest_by_key: dict[tuple[str, str, str, str, float], GoldPriceRecord] = {}
    for rec in records:
        key = (rec.price_date, rec.source_id, rec.brand, rec.series, rec.weight_gram)
        existing = latest_by_key.get(key)
        if existing is None or rec.scraped_at_utc >= existing.scraped_at_utc:
            latest_by_key[key] = rec

    daily_records: list[GoldPriceRecord] = []
    for rec in latest_by_key.values():
        daily_records.append(rec.model_copy(update={"granularity": Granularity.DAILY}))
    return daily_records
