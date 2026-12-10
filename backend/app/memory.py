"""Long-term memory: durable per-user profile facts (SQLite), isolated by user_id.

Short-term memory (the conversation) lives in the LangGraph checkpointer, keyed by thread_id.
Extraction is deterministic and runs on text that has ALREADY been PII-redacted, and values are
re-checked on write, so personal data can never be stored.
"""
import re
import sqlite3
import threading
import time

from .config import settings
from .guardrails import redact_pii

_lock = threading.Lock()
_ASSET = re.compile(r"\b([A-Z]{2,4}-\d{3})\b")
_LINE = re.compile(
    r"\bI(?:'m| am)?\s+(?:supervis\w+|run\w*|manag\w+|overse\w+|lead\w*|in charge of|responsible for|work\w*\s+(?:on|in))\s+"
    r"(?:the\s+)?(line\s*[\w-]+)(?:[,.\s]+(?:it'?s|which is|that'?s)\s+(?:the\s+)?([a-z][a-z \-]{2,30}?))?"
    r"(?=\s*(?:[.!,]|$)|\s+(?:on|during|in|at|nights?|days?|shift)\b)",
    re.I,
)
# "I'm on night shift", "I work the second shift", "I am the night shift supervisor": a statement by the user (the
# subject "I" must be in the same clause, so "what applies on night shift?" is never stored as a fact).
_SHIFT = re.compile(r"\bI\b[^.?!]{0,50}?\b(day|night|swing|morning|afternoon|evening|first|second|third)\s+shift\b", re.I)
_NAME = re.compile(r"\b(?i:my name is|call me)\s+([A-Z][a-z]{1,20})\b")
MAX_FACTS = 20


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(settings.store_dir / "memory.sqlite")
    con.execute(
        "CREATE TABLE IF NOT EXISTS facts(user_id TEXT, key TEXT, value TEXT, updated_at REAL, PRIMARY KEY(user_id, key))"
    )
    return con


def get_profile(user_id: str) -> dict:
    with _lock, _db() as con:
        rows = con.execute("SELECT key, value FROM facts WHERE user_id=? ORDER BY key", (user_id,)).fetchall()
    return {k: v for k, v in rows}


def list_facts(user_id: str) -> list[dict]:
    with _lock, _db() as con:
        rows = con.execute("SELECT key, value, updated_at FROM facts WHERE user_id=? ORDER BY key", (user_id,)).fetchall()
    return [{"key": k, "value": v, "updated_at": t} for k, v, t in rows]


def set_fact(user_id: str, key: str, value: str) -> bool:
    clean, pii = redact_pii(value)
    if pii:  # never persist personal data
        return False
    with _lock, _db() as con:
        n = con.execute("SELECT COUNT(*) FROM facts WHERE user_id=?", (user_id,)).fetchone()[0]
        exists = con.execute("SELECT 1 FROM facts WHERE user_id=? AND key=?", (user_id, key)).fetchone()
        if not exists and n >= MAX_FACTS:
            return False
        con.execute("INSERT OR REPLACE INTO facts VALUES(?,?,?,?)", (user_id, key, clean[:200], time.time()))
    return True


def delete_fact(user_id: str, key: str) -> bool:
    with _lock, _db() as con:
        return con.execute("DELETE FROM facts WHERE user_id=? AND key=?", (user_id, key)).rowcount > 0


def extract_facts(text: str) -> dict[str, str]:
    """Durable facts a supervisor states about themselves. Rule-based so it is auditable and free."""
    facts: dict[str, str] = {}
    # only statements: a sentence ending in "?" is a question, whatever it mentions
    text = " ".join(x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if not x.rstrip().endswith("?"))
    if m := _LINE.search(text):
        line = re.sub(r"\s+", " ", m.group(1)).title().replace("Line", "Line ", 1).replace("Line  ", "Line ")
        facts["line"] = f"{line} ({m.group(2).strip()})" if m.group(2) else line
    if m := _SHIFT.search(text):
        facts["shift"] = m.group(1).lower()
    if m := _NAME.search(text):
        facts["name"] = m.group(1)
    return facts


def remember_turn(user_id: str, redacted_user_text: str) -> dict[str, str]:
    """Persist facts from one (already redacted) user message. Returns what was stored."""
    stored = {}
    for k, v in extract_facts(redacted_user_text).items():
        if set_fact(user_id, k, v):
            stored[k] = v
    assets = _ASSET.findall(redacted_user_text)
    if assets:
        prev = [a for a in get_profile(user_id).get("recent_assets", "").split(",") if a]
        merged = list(dict.fromkeys(assets + prev))[:5]
        if set_fact(user_id, "recent_assets", ",".join(merged)):
            stored["recent_assets"] = ",".join(merged)
    return stored


def render_profile(profile: dict) -> str:
    if not profile:
        return "(nothing remembered about this user yet)"
    return "\n".join(f"- {k}: {v}" for k, v in profile.items())
