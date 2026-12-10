"""Equipment register, maintenance history and PM-due tools."""
from datetime import timedelta

import re

from .errors import invalid, not_found
from .store import load_json, norm_id, parse_date, today

STATUSES = {"running", "idle", "fault", "maintenance"}


def _pm_status(eq: dict, as_of) -> dict:
    due = parse_date(eq["next_pm_due"], "next_pm_due")
    days = (due - as_of).days
    state = "overdue" if days < 0 else "due_soon" if days <= 14 else "ok"
    return {"state": state, "days_until_due": days, "due_date": due.isoformat()}


def _enrich(eq: dict, as_of=None) -> dict:
    return {**eq, "pm_status": _pm_status(eq, as_of or today())}


def list_equipment(line: str | None = None, status: str | None = None, type: str | None = None) -> dict:
    if status is not None and status.lower() not in STATUSES:
        raise invalid(f"status must be one of {sorted(STATUSES)}.")
    items = load_json("equipment")
    out = [
        e for e in items
        if (not line or e["line"].lower() == line.strip().lower())
        and (not status or e["status"] == status.lower())
        and (not type or e["type"] == type.strip().lower())
    ]
    return {"count": len(out), "equipment": [_enrich(e) for e in out]}


def get_equipment(equipment_id: str) -> dict:
    eid = norm_id(equipment_id, "equipment_id")
    for e in load_json("equipment"):
        if e["id"] == eid:
            return _enrich(e)
    raise not_found("Equipment", eid)


def get_maintenance_history(equipment_id: str, limit: int = 5) -> dict:
    eq = get_equipment(equipment_id)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
        raise invalid("limit must be an integer from 1 to 50.")
    rows = [h for h in load_json("maintenance_history") if h["equipment_id"] == eq["id"]]
    rows.sort(key=lambda h: h["date"], reverse=True)
    return {"equipment_id": eq["id"], "count": len(rows[:limit]), "total": len(rows), "history": rows[:limit]}


def pm_due_report(within_days: int = 14, as_of: str | None = None) -> dict:
    if not isinstance(within_days, int) or isinstance(within_days, bool) or not 0 <= within_days <= 365:
        raise invalid("within_days must be an integer from 0 to 365.")
    day = parse_date(as_of, "as_of") if as_of else today()
    horizon = day + timedelta(days=within_days)
    overdue, upcoming = [], []
    for e in load_json("equipment"):
        due = parse_date(e["next_pm_due"], "next_pm_due")
        row = {"id": e["id"], "name": e["name"], "criticality": e["criticality"],
               "due_date": due.isoformat(), "days_until_due": (due - day).days}
        if due < day:
            overdue.append(row)
        elif due <= horizon:
            upcoming.append(row)
    overdue.sort(key=lambda r: r["days_until_due"])
    upcoming.sort(key=lambda r: r["days_until_due"])
    return {"as_of": day.isoformat(), "within_days": within_days, "overdue": overdue, "due_soon": upcoming}


# ---- resolving loose references ("the press", "CNC 2") to machine IDs ----------
_STOP = {"the", "a", "an", "on", "at", "in", "of", "for", "to", "is", "ok", "machine", "equipment", "unit", "number", "no", "my", "our", "that", "this"}
_SYN = {"molder": "mold", "molding": "mold", "moulding": "mold", "welder": "weld", "welding": "weld", "robot": "weld", "robotic": "weld",
        "machining": "cnc", "mill": "cnc", "milling": "cnc", "presses": "press", "compressors": "compressor", "conveyors": "conveyor",
        "coordinate": "cmm", "stamping": "press"}


def _tok(text: str) -> list[str]:
    out = []
    for t in re.findall(r"[a-z]+|\d+", str(text).lower()):
        t = _SYN.get(t, t)
        if t not in _STOP:
            out.append(t)
    return out


def _vocab(e: dict) -> set[str]:
    words = " ".join(str(e.get(k, "")) for k in ("id", "name", "type", "subtype", "line", "location", "manufacturer", "model"))
    toks = set(_tok(words)) | set(_tok(e["type"].replace("_", " ")))
    return toks


def resolve_equipment(query: str) -> dict:
    """Map a loose reference to machine IDs. Whole-word matching only ('press' never matches 'compressor').

    status: exact (an ID was given) | unique (one machine fits, an assumption the caller must state)
            | ambiguous (several fit: ask the user) | none.
    """
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 100:
        raise invalid("query must be 2-100 characters.")
    items = load_json("equipment")
    squashed = re.sub(r"[^a-z0-9]", "", query.lower())
    for e in items:  # an ID, typed any way: "PRESS-201", "press 201", "press201"
        if re.sub(r"[^a-z0-9]", "", e["id"].lower()) in squashed and re.search(r"\d", squashed):
            return {"status": "exact", "query": query, "matches": [_brief(e)], "assumption": None, "question": None}
    toks = _tok(query)
    known = set().union(*(_vocab(e) for e in items))
    toks = [t for t in toks if t in known]
    if not toks:
        return {"status": "none", "query": query, "matches": [], "assumption": None,
                "question": "I couldn't tell which machine you mean. Which machine ID is it?",
                "known_ids": [e["id"] for e in items]}
    hits = [e for e in items if all(t in _vocab(e) for t in toks)]
    if not hits:
        return {"status": "none", "query": query, "matches": [], "assumption": None,
                "question": "No machine fits all of that. Which machine ID do you mean?", "known_ids": [e["id"] for e in items]}
    if len(hits) == 1:
        m = _brief(hits[0])
        return {"status": "unique", "query": query, "matches": [m],
                "assumption": f"I took '{query.strip()}' to mean {m['id']} ({m['name']}); it is the only machine that fits.",
                "question": None}
    names = ", ".join(f"{h['id']} ({h['name']})" for h in hits)
    return {"status": "ambiguous", "query": query, "matches": [_brief(h) for h in hits], "assumption": None,
            "question": f"Which machine do you mean: {names}?"}


def _brief(e: dict) -> dict:
    return {k: e.get(k) for k in ("id", "name", "type", "subtype", "line", "status") if e.get(k) is not None}
