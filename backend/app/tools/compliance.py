"""Compliance register lookup."""
from datetime import timedelta

from .errors import invalid
from .store import load_json, parse_date, today


def get_compliance(query: str | None = None, domain: str | None = None) -> dict:
    if domain is not None and domain not in ("safety", "quality"):
        raise invalid("domain must be 'safety' or 'quality'.")
    if query is not None and not 2 <= len(str(query).strip()) <= 100:
        raise invalid("query must be 2-100 characters.")
    q = query.strip().lower() if query else None
    now, out = today(), []
    for r in load_json("compliance"):
        if domain and r["domain"] != domain:
            continue
        if q and not any(q in str(r[k]).lower() for k in ("id", "standard", "topic", "title", "requirement")):
            continue
        due = parse_date(r["last_review"], "last_review") + timedelta(days=r["review_frequency_days"])
        out.append({**r, "next_review_due": due.isoformat(), "review_overdue": due < now})
    return {"count": len(out), "items": out}
