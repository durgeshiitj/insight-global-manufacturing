"""Work-order drafting with human approval. Orders start as 'pending_approval'."""
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..config import settings
from .equipment import get_equipment
from .errors import ToolError, invalid, not_found
from .store import load_json, norm_id

PRIORITIES = ("P1", "P2", "P3", "P4")
_LOCK = threading.RLock()
_PATH: Path | None = None  # tests may override


def _path() -> Path:
    p = _PATH or Path(settings.store_dir) / "work_orders.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load() -> list[dict]:
    p = _path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("not a list")
        return data
    except (ValueError, OSError):
        p.replace(p.with_suffix(".corrupt"))  # keep the evidence, start clean
        return []


def _save(rows: list[dict]) -> None:
    p = _path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    tmp.replace(p)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(value, field: str, lo: int, hi: int) -> str:
    if not isinstance(value, str) or not lo <= len(value.strip()) <= hi:
        raise invalid(f"{field} must be {lo}-{hi} characters.")
    return value.strip()


def create_work_order(equipment_id: str, title: str, description: str, priority: str = "P3",
                      requested_by: str = "supervisor", error_code: str | None = None) -> dict:
    eq = get_equipment(equipment_id)
    title = _text(title, "title", 5, 120)
    description = _text(description, "description", 10, 2000)
    requested_by = _text(requested_by, "requested_by", 1, 60)
    priority = str(priority).upper()
    if priority not in PRIORITIES:
        raise invalid(f"priority must be one of {list(PRIORITIES)}.")
    notes = []
    code = None
    if error_code:
        code = norm_id(error_code, "error_code")
        rec = next((e for e in load_json("error_codes") if e["code"] == code), None)
        if not rec:
            raise not_found("Error code", code)
        if rec["equipment_type"] != eq["type"]:
            raise invalid(f"Error code {code} does not apply to {eq['id']} ({eq['type']}).")
        if rec.get("subtype") and eq.get("subtype") and rec["subtype"] != eq["subtype"]:
            raise invalid(f"Error code {code} applies to {rec['subtype']} presses only; {eq['id']} is a {eq['subtype']} press.")
        if rec["safety_critical"] and priority != "P1":
            priority = "P1"
            notes.append(f"Priority raised to P1 because {code} is safety critical (POL-MNT-001).")
    with _LOCK:
        rows = _load()
        dup = next((w for w in rows if w["equipment_id"] == eq["id"] and w.get("error_code") == code
                    and code and w["status"] in ("pending_approval", "approved")), None)
        if dup:
            raise ToolError("CONFLICT", f"Open work order {dup['id']} already exists for {eq['id']} / {code} ({dup['status']}).")
        wo = {"id": f"WO-{uuid.uuid4().hex[:8].upper()}", "equipment_id": eq["id"], "title": title,
              "description": description, "priority": priority, "error_code": code,
              "requested_by": requested_by, "status": "pending_approval", "created_at": _now(),
              "decided_by": None, "decided_at": None, "notes": notes}
        rows.append(wo)
        _save(rows)
    return wo


def get_work_order(work_order_id: str) -> dict:
    wid = norm_id(work_order_id, "work_order_id")
    with _LOCK:
        for w in _load():
            if w["id"] == wid:
                return w
    raise not_found("Work order", wid)


def list_work_orders(status: str | None = None, equipment_id: str | None = None) -> dict:
    if status is not None and status not in ("pending_approval", "approved", "rejected"):
        raise invalid("status must be pending_approval, approved or rejected.")
    eid = norm_id(equipment_id, "equipment_id") if equipment_id else None
    with _LOCK:
        rows = [w for w in _load() if (not status or w["status"] == status) and (not eid or w["equipment_id"] == eid)]
    return {"count": len(rows), "work_orders": rows}


def decide_work_order(work_order_id: str, decision: str, approver: str, edits: dict | None = None) -> dict:
    wid = norm_id(work_order_id, "work_order_id")
    if decision not in ("approve", "reject"):
        raise invalid("decision must be 'approve' or 'reject'.")
    approver = _text(approver, "approver", 1, 60)
    if edits is not None and not isinstance(edits, dict):
        raise invalid("edits must be an object.")
    with _LOCK:
        rows = _load()
        wo = next((w for w in rows if w["id"] == wid), None)
        if not wo:
            raise not_found("Work order", wid)
        if wo["status"] != "pending_approval":
            raise ToolError("CONFLICT", f"Work order {wid} is already {wo['status']}.")
        for k, v in (edits or {}).items():
            if k == "priority":
                if str(v).upper() not in PRIORITIES:
                    raise invalid(f"priority must be one of {list(PRIORITIES)}.")
                v = str(v).upper()
            elif k == "title":
                v = _text(v, "title", 5, 120)
            elif k == "description":
                v = _text(v, "description", 10, 2000)
            else:
                raise invalid(f"Field '{k}' cannot be edited. Editable: priority, title, description.")
            wo[k] = v
        wo["status"] = "approved" if decision == "approve" else "rejected"
        wo["decided_by"], wo["decided_at"] = approver, _now()
        _save(rows)
    return wo
