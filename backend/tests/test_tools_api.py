"""Smoke + contract tests for the business tools and REST routes (own app: no dependency on main.py)."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.tools import docs, registry, safe_invoke, work_orders
from app.tools.errors import ToolError
from app.tools.store import load_json


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setattr(work_orders, "_PATH", tmp_path / "wo.json")
    monkeypatch.setenv("PLANT_AS_OF", "2026-12-10")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


# ---- data integrity ----------------------------------------------------------
def test_every_error_code_points_to_a_real_procedure():
    ids = {d["doc_id"] for d in docs.list_documents()["documents"]}
    for e in load_json("error_codes"):
        assert e["procedure_id"] in ids, e["code"]


def test_error_codes_unique_and_documented_in_procedures():
    codes = [e["code"] for e in load_json("error_codes")]
    assert len(codes) == len(set(codes))
    for e in load_json("error_codes"):
        text = docs.get_document(e["procedure_id"])["text"]
        assert e["code"] in text, f"{e['code']} missing from {e['procedure_id']}"


def test_all_three_sources_have_docs_and_front_matter():
    for src in ("safety", "maintenance", "quality"):
        rows = docs.list_documents(source=src)["documents"]
        assert len(rows) >= 6
        assert all(r["source"] == src and r["title"] for r in rows)


def test_equipment_references_are_consistent():
    eq = {e["id"]: e for e in load_json("equipment")}
    for h in load_json("maintenance_history"):
        assert h["equipment_id"] in eq
    types = {e["type"] for e in eq.values()}
    assert {e["equipment_type"] for e in load_json("error_codes")} <= types


# ---- tools -------------------------------------------------------------------
def test_error_code_lookup_and_mismatch_warning():
    r = registry.invoke("lookup_error_code", {"code": "p210", "equipment_id": "PRESS-201"})
    assert r["safety_critical"] and r["procedure_id"] == "FP-PRS-002"
    r = registry.invoke("lookup_error_code", {"code": "E101", "equipment_id": "PRESS-201"})
    assert any("belongs to" in w for w in r["warnings"])


def test_pm_due_report_flags_overdue():
    r = registry.invoke("pm_due_report", {"within_days": 14})
    assert {x["id"] for x in r["overdue"]} == {"PRESS-201", "COMP-501"}


def test_measurement_check_and_cpk():
    ok = registry.invoke("check_measurement", {"part_number": "PN-1001", "characteristic": "outer_diameter", "value": 25.005})
    assert ok["in_spec"] is True
    bad = registry.invoke("check_measurement", {"part_number": "PN-1001", "characteristic": "outer_diameter", "value": 25.02})
    assert bad["in_spec"] is False and "SOP-QLT-004" in bad["recommended_action"]
    cpk = registry.invoke("calculate_cpk", {"part_number": "PN-1001", "characteristic": "outer_diameter",
                                            "values": [25.001, 24.999, 25.002, 25.000, 24.998, 25.001]})
    assert cpk["cpk"] > 1.33


def test_work_order_lifecycle_and_rules():
    wo = registry.invoke("create_work_order", {"equipment_id": "press-201", "title": "Light curtain fault",
                                               "description": "P210 tripped repeatedly on first shift.",
                                               "priority": "P3", "error_code": "P210"})
    assert wo["status"] == "pending_approval" and wo["priority"] == "P1"  # safety code forces P1
    with pytest.raises(ToolError) as dup:
        registry.invoke("create_work_order", {"equipment_id": "PRESS-201", "title": "Light curtain again",
                                              "description": "Duplicate of the open one.", "error_code": "P210"})
    assert dup.value.code == "CONFLICT"
    done = registry.invoke("decide_work_order", {"work_order_id": wo["id"], "decision": "approve", "approver": "J. Lee"})
    assert done["status"] == "approved"
    with pytest.raises(ToolError) as again:
        registry.invoke("decide_work_order", {"work_order_id": wo["id"], "decision": "reject", "approver": "J. Lee"})
    assert again.value.code == "CONFLICT"


def test_safe_invoke_never_raises():
    assert safe_invoke("nope")["error"]["code"] == "NOT_FOUND"
    assert safe_invoke("get_equipment_status", {"equipment_id": "../etc"})["error"]["code"] == "INVALID_INPUT"
    assert safe_invoke("get_equipment_status", {"equipment_id": "X-1", "extra": 1})["error"]["code"] == "INVALID_INPUT"


def test_langchain_tools_build_and_return_json_errors():
    tools = {t.name: t for t in registry.to_langchain_tools()}
    assert len(tools) == len(registry.TOOLS)
    assert '"ok": false' in tools["get_equipment_status"].invoke({"equipment_id": "NOPE-1"})


# ---- REST --------------------------------------------------------------------
def test_rest_happy_paths(client):
    assert client.get("/api/equipment?status=fault").json()["equipment"][0]["id"] == "CNC-102"
    assert client.get("/api/equipment/cnc-101").json()["pm_status"]["state"] == "ok"
    assert client.get("/api/equipment/PRESS-201/maintenance?limit=2").json()["count"] == 2
    assert client.get("/api/error-codes/E140").json()["safety_critical"] is True
    assert client.get("/api/documents/SOP-SAF-001").json()["sections"]
    r = client.get("/api/documents?q=lockout hydraulic&source=safety").json()
    assert r["results"][0]["doc_id"] == "SOP-SAF-001"
    assert client.get("/api/compliance?query=press").json()["items"][0]["status"] == "action_required"
    assert client.get("/api/quality/specs/pn-3003").json()["characteristics"]
    assert any(t["name"] == "create_work_order" for t in client.get("/api/tools").json()["tools"])


def test_rest_errors_use_error_body(client):
    for url, status, code in [
        ("/api/equipment/NOPE-9", 404, "NOT_FOUND"),
        ("/api/equipment/bad%20id", 422, "INVALID_INPUT"),
        ("/api/equipment?status=exploded", 422, "INVALID_INPUT"),
        ("/api/equipment/CNC-101/maintenance?limit=abc", 422, "INVALID_INPUT"),
        ("/api/documents?source=hr&q=x", 422, "INVALID_INPUT"),
        ("/api/documents/NOPE-1", 404, "NOT_FOUND"),
        ("/api/error-codes/ZZZ9", 404, "NOT_FOUND"),
    ]:
        r = client.get(url)
        assert r.status_code == status, url
        assert set(r.json()) == {"code", "message"} and r.json()["code"] == code, url


def test_rest_post_validation(client):
    assert client.post("/api/quality/check", content="not json").json()["code"] == "INVALID_INPUT"
    assert client.post("/api/quality/check", json=[1]).status_code == 422
    assert client.post("/api/quality/check", json={"part_number": "PN-1001", "characteristic": "outer_diameter",
                                                   "value": "abc"}).status_code == 422
    r = client.post("/api/work-orders", json={"equipment_id": "CNC-102", "title": "Spindle overload",
                                              "description": "E101 twice on 2nd shift.", "error_code": "E101"})
    assert r.status_code == 201
    wid = r.json()["id"]
    assert client.post(f"/api/work-orders/{wid}/decision", json={"decision": "maybe", "approver": "x"}).status_code == 422
    assert client.post(f"/api/work-orders/{wid}/decision", json={"decision": "approve", "approver": "J. Lee",
                                                                 "edits": {"priority": "p2"}}).json()["priority"] == "P2"
    assert client.post("/api/work-orders", json={"equipment_id": "CNC-102", "title": "x"}).status_code == 422
    assert client.post("/api/tools/ghost", json={}).status_code == 404


# ---- regressions from the audit ---------------------------------------------
@pytest.mark.parametrize("tool,args", [
    ("check_measurement", {"part_number": "PN-1001", "characteristic": "outer_diameter", "value": True}),
    ("calculate_cpk", {"part_number": "PN-1001", "characteristic": "outer_diameter", "values": [1, 2, 3, 4, True]}),
    ("get_maintenance_history", {"equipment_id": "CNC-101", "limit": True}),
])
def test_bool_is_not_a_number(tool, args):
    assert safe_invoke(tool, args)["error"]["code"] == "INVALID_INPUT"


def test_bool_still_ok_for_boolean_fields():
    assert safe_invoke("list_error_codes", {"safety_critical": True})["ok"]


def test_real_app_unmatched_route_uses_error_body():
    from app.main import app as real_app
    with TestClient(real_app) as c:
        r = c.get("/api/equipment/..%2F..%2Fetc")
        assert r.status_code == 404 and r.json() == {"code": "NOT_FOUND", "message": "No such endpoint."}
        r = c.post("/api/equipment")
        assert r.status_code == 405 and set(r.json()) == {"code", "message"}


# ---- ambiguity: resolve_equipment and the work-order confirmation guard ------
@pytest.mark.parametrize("query,status,ids", [
    ("press", "ambiguous", {"PRESS-201", "PRESS-202", "INJ-601"}),   # injection molding PRESS counts too
    ("the compressor", "ambiguous", {"COMP-501", "COMP-502"}),       # and 'compressor' must not match 'press'
    ("CNC", "ambiguous", {"CNC-101", "CNC-102"}),
    ("hydraulic press", "unique", {"PRESS-201"}),
    ("mechanical press", "unique", {"PRESS-202"}),
    ("press 201", "exact", {"PRESS-201"}),
    ("PRESS-202", "exact", {"PRESS-202"}),
    ("welding robot", "unique", {"WELD-401"}),
    ("line B", "ambiguous", {"PRESS-201", "PRESS-202"}),
    ("zzzz", "none", set()),
])
def test_resolve_equipment(query, status, ids):
    r = registry.invoke("resolve_equipment", {"query": query})
    assert r["status"] == status and {m["id"] for m in r["matches"]} == ids
    assert bool(r["question"]) == (status in ("ambiguous", "none"))
    assert bool(r["assumption"]) == (status == "unique")


def test_resolve_equipment_rest_route_and_validation(client):
    assert client.get("/api/equipment/resolve?query=press").json()["status"] == "ambiguous"
    assert client.get("/api/equipment/resolve").status_code == 422
    assert client.get("/api/equipment/PRESS-202").json()["subtype"] == "mechanical"


def test_error_code_subtype_mismatch_is_flagged_and_blocks_work_orders():
    w = registry.invoke("lookup_error_code", {"code": "P240", "equipment_id": "PRESS-201"})["warnings"]
    assert any("mechanical presses only" in x for x in w)
    assert registry.invoke("lookup_error_code", {"code": "P240", "equipment_id": "PRESS-202"})["active_on_equipment"] is False
    with pytest.raises(ToolError) as e:
        registry.invoke("create_work_order", {"equipment_id": "PRESS-201", "title": "Brake monitor", "description": "P240 on the hydraulic press?", "error_code": "P240"})
    assert e.value.code == "INVALID_INPUT"


def test_superseded_document_is_marked():
    d = docs.get_document("SOP-MNT-003")
    assert d["status"] == "superseded" and d["superseded_by"] == "SOP-MNT-002"
    assert "superseded" in d["text"].lower()


def test_machine_confirmation_guard():
    from langchain_core.messages import AIMessage, HumanMessage
    from app.graph.nodes import _machine_confirmed as ok
    H, A = HumanMessage, AIMessage
    assert not ok("PRESS-201", [H("raise a work order for the press, curtain keeps tripping")])
    assert ok("PRESS-201", [H("work order for press 201 please")])
    assert ok("PRESS-201", [H("raise a work order for the press"), A("Which press? PRESS-201 or PRESS-202?"), H("the first one")])
    assert not ok("PRESS-201", [H("raise a work order for the press"), A("I'll draft one for PRESS-201.")])  # no reply yet
