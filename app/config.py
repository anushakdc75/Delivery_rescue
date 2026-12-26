"""Runtime settings and the one clock the whole app uses (tests pin it)."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
ROOT = Path(__file__).resolve().parent.parent
_clock = None


def now() -> datetime:
    return _clock() if _clock else datetime.now(IST)


def set_clock(fn) -> None:
    global _clock
    _clock = fn


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def flag(name: str) -> bool:
    return env(name).lower() in {"1", "true", "yes"}


def tms_base() -> str:
    return env("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")


def brand_config(brand: str) -> dict:
    data = json.loads((ROOT / "config" / "brands.json").read_text(encoding="utf-8"))
    return {**data["default"], **data.get("brands", {}).get(brand, {})}
