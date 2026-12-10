"""Read-only access to the synthetic plant data (backend/data)."""
import json
import os
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from ..config import settings
from .errors import ToolError, invalid

BACKEND_DIR = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    p = settings.data_dir
    return p if p.is_absolute() else (BACKEND_DIR / p)


def today() -> date:
    """'Today' for due-date logic. Override with PLANT_AS_OF=YYYY-MM-DD for repeatable demos."""
    raw = os.environ.get("PLANT_AS_OF")
    return parse_date(raw, "PLANT_AS_OF") if raw else date.today()


def parse_date(value, field: str = "date") -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise invalid(f"{field} must be an ISO date (YYYY-MM-DD).")


@lru_cache(maxsize=None)
def load_json(name: str) -> list[dict]:
    path = data_dir() / "structured" / f"{name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ToolError("DATA_UNAVAILABLE", f"Data file '{name}.json' is missing.")
    except json.JSONDecodeError as e:
        raise ToolError("DATA_UNAVAILABLE", f"Data file '{name}.json' is corrupt: {e.msg}.")
    if not isinstance(data, list):
        raise ToolError("DATA_UNAVAILABLE", f"Data file '{name}.json' must contain a list.")
    return data


def clear_cache() -> None:
    load_json.cache_clear()


_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")


def norm_id(value, field: str) -> str:
    """Validate and upper-case an identifier such as CNC-101, E101 or PN-1001."""
    if not isinstance(value, str) or not _ID_RE.match(value.strip()):
        raise invalid(f"{field} must be 1-40 characters: letters, digits, '.', '_' or '-'.")
    return value.strip().upper()
