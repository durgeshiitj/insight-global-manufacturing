"""REST API over the business tools. Every error is returned as schemas.ErrorBody.

Mount with:  app.include_router(plant_router)   (from app.api.routes import router as plant_router)
"""
import functools
import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..schemas import ErrorBody
from ..tools import registry
from ..tools.errors import ToolError, invalid

log = logging.getLogger("plant.api")
router = APIRouter(prefix="/api", tags=["plant"])


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content=ErrorBody(code=code, message=message).model_dump())


def handled(fn):
    """Convert ToolError / unexpected failures to ErrorBody responses."""
    @functools.wraps(fn)
    async def wrapper(*a, **kw):
        try:
            return await fn(*a, **kw)
        except ToolError as e:
            return _error(e.status, e.code, e.message)
        except Exception:
            log.exception("unhandled error in %s", fn.__name__)
            return _error(500, "INTERNAL_ERROR", "Unexpected server error.")
    return wrapper


async def _body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise invalid("Request body must be valid JSON.")
    if not isinstance(data, dict):
        raise invalid("Request body must be a JSON object.")
    return data


def _q(request: Request, *names: str) -> dict[str, Any]:
    """Query params as tool args; numeric/boolean strings are coerced by the tool's pydantic schema."""
    return {n: request.query_params[n] for n in names if n in request.query_params}


# ---- equipment & maintenance -------------------------------------------------
@router.get("/equipment")
@handled
async def list_equipment(request: Request):
    return registry.invoke("list_equipment", _q(request, "line", "status", "type"))


@router.get("/equipment/resolve")
@handled
async def resolve_equipment(request: Request):
    return registry.invoke("resolve_equipment", _q(request, "query"))


@router.get("/equipment/{equipment_id}")
@handled
async def equipment_detail(equipment_id: str):
    return registry.invoke("get_equipment_status", {"equipment_id": equipment_id})


@router.get("/equipment/{equipment_id}/maintenance")
@handled
async def equipment_history(equipment_id: str, request: Request):
    return registry.invoke("get_maintenance_history", {"equipment_id": equipment_id, **_q(request, "limit")})


@router.get("/maintenance/pm-due")
@handled
async def pm_due(request: Request):
    return registry.invoke("pm_due_report", _q(request, "within_days", "as_of"))


# ---- error codes -------------------------------------------------------------
@router.get("/error-codes")
@handled
async def error_codes(request: Request):
    return registry.invoke("list_error_codes", _q(request, "equipment_type", "safety_critical"))


@router.get("/error-codes/{code}")
@handled
async def error_code(code: str, request: Request):
    return registry.invoke("lookup_error_code", {"code": code, **_q(request, "equipment_id")})


# ---- documents & compliance --------------------------------------------------
@router.get("/documents")
@handled
async def documents(request: Request):
    q = request.query_params.get("q")
    if q:
        return registry.invoke("search_documents", {"query": q, **_q(request, "source", "limit")})
    return registry.invoke("list_documents", _q(request, "source", "doc_type"))


@router.get("/documents/{doc_id}")
@handled
async def document(doc_id: str):
    return registry.invoke("get_document", {"doc_id": doc_id})


@router.get("/compliance")
@handled
async def compliance(request: Request):
    return registry.invoke("get_compliance", _q(request, "query", "domain"))


# ---- quality -----------------------------------------------------------------
@router.get("/quality/specs/{part_number}")
@handled
async def quality_spec(part_number: str):
    return registry.invoke("get_inspection_spec", {"part_number": part_number})


@router.post("/quality/check")
@handled
async def quality_check(request: Request):
    return registry.invoke("check_measurement", await _body(request))


@router.post("/quality/cpk")
@handled
async def quality_cpk(request: Request):
    return registry.invoke("calculate_cpk", await _body(request))


# ---- work orders -------------------------------------------------------------
@router.get("/work-orders")
@handled
async def work_orders(request: Request):
    return registry.invoke("list_work_orders", _q(request, "status", "equipment_id"))


@router.post("/work-orders")
@handled
async def create_work_order(request: Request):
    return JSONResponse(status_code=201, content=registry.invoke("create_work_order", await _body(request)))


@router.get("/work-orders/{work_order_id}")
@handled
async def work_order(work_order_id: str):
    return registry.invoke("get_work_order", {"work_order_id": work_order_id})


@router.post("/work-orders/{work_order_id}/decision")
@handled
async def work_order_decision(work_order_id: str, request: Request):
    return registry.invoke("decide_work_order", {**await _body(request), "work_order_id": work_order_id})


# ---- generic tool access (agent debugging / UI) ------------------------------
@router.get("/tools")
@handled
async def tools():
    return {"tools": registry.list_tool_specs()}


@router.post("/tools/{name}")
@handled
async def call_tool(name: str, request: Request):
    return {"tool": name, "result": registry.invoke(name, await _body(request))}
