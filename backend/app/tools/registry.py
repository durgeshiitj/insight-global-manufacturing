"""Tool registry: one place that validates input and exposes tools to the API and the agent."""
import json
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import compliance, docs, equipment, error_codes, quality, work_orders
from .errors import ToolError, invalid


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _no_bool_for_numbers(cls, data):
        """pydantic's lax mode turns true into 1 / 1.0; reject it for every non-boolean field."""
        if not isinstance(data, dict):
            return data
        for k, v in data.items():
            f = cls.model_fields.get(k)
            if f is None:
                continue
            ann = str(f.annotation)
            if isinstance(v, bool) and "bool" not in ann:
                raise ValueError(f"{k} must not be a boolean")
            if isinstance(v, list) and any(isinstance(x, bool) for x in v) and "bool" not in ann:
                raise ValueError(f"{k} must not contain booleans")
        return data


class NoArgs(_Args):
    pass


class ListEquipmentArgs(_Args):
    line: str | None = None
    status: str | None = None
    type: str | None = None


class EquipmentIdArgs(_Args):
    equipment_id: str = Field(min_length=1, max_length=40)


class HistoryArgs(EquipmentIdArgs):
    limit: int = Field(5, ge=1, le=50)


class PmDueArgs(_Args):
    within_days: int = Field(14, ge=0, le=365)
    as_of: str | None = None


class ResolveArgs(_Args):
    query: str = Field(min_length=2, max_length=100)


class ErrorCodeArgs(_Args):
    code: str = Field(min_length=1, max_length=40)
    equipment_id: str | None = None


class ListCodesArgs(_Args):
    equipment_type: str | None = None
    safety_critical: bool | None = None


class ListDocsArgs(_Args):
    source: Literal["safety", "maintenance", "quality"] | None = None
    doc_type: str | None = None


class DocIdArgs(_Args):
    doc_id: str = Field(min_length=1, max_length=40)


class SearchDocsArgs(_Args):
    query: str = Field(min_length=2, max_length=200)
    source: Literal["safety", "maintenance", "quality"] | None = None
    limit: int = Field(5, ge=1, le=20)


class ComplianceArgs(_Args):
    query: str | None = Field(None, min_length=2, max_length=100)
    domain: Literal["safety", "quality"] | None = None


class PartArgs(_Args):
    part_number: str = Field(min_length=1, max_length=40)


class MeasureArgs(PartArgs):
    characteristic: str = Field(min_length=1, max_length=60)
    value: float


class CpkArgs(PartArgs):
    characteristic: str = Field(min_length=1, max_length=60)
    values: list[float] = Field(min_length=5, max_length=1000)


class CreateWOArgs(EquipmentIdArgs):
    title: str = Field(min_length=5, max_length=120)
    description: str = Field(min_length=10, max_length=2000)
    priority: Literal["P1", "P2", "P3", "P4"] = "P3"
    requested_by: str = Field("supervisor", min_length=1, max_length=60)
    error_code: str | None = None


class ListWOArgs(_Args):
    status: Literal["pending_approval", "approved", "rejected"] | None = None
    equipment_id: str | None = None


class WOIdArgs(_Args):
    work_order_id: str = Field(min_length=1, max_length=40)


class DecideWOArgs(WOIdArgs):
    decision: Literal["approve", "reject"]
    approver: str = Field(min_length=1, max_length=60)
    edits: dict | None = None


class Tool:
    def __init__(self, name: str, description: str, args: type[_Args], fn: Callable, writes: bool = False):
        self.name, self.description, self.args, self.fn, self.writes = name, description, args, fn, writes

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "writes": self.writes,
                "input_schema": self.args.model_json_schema()}


_TOOLS = [
    Tool("list_equipment", "List plant equipment, optionally filtered by line, status (running/idle/fault/maintenance) or type.", ListEquipmentArgs, equipment.list_equipment),
    Tool("resolve_equipment", "Map a loose machine reference (\"the press\", \"CNC\", \"line B welder\") to machine IDs. Returns status exact/unique/ambiguous/none. Call it BEFORE any machine-specific tool when the user did not give an exact ID; if ambiguous, ask the user which machine.", ResolveArgs, equipment.resolve_equipment),
    Tool("get_equipment_status", "Get one machine's status, open faults, criticality and preventive-maintenance (PM) due state.", EquipmentIdArgs, equipment.get_equipment),
    Tool("get_maintenance_history", "Get recent maintenance history (PM and corrective) for a machine.", HistoryArgs, equipment.get_maintenance_history),
    Tool("pm_due_report", "List machines whose preventive maintenance is overdue or due within N days.", PmDueArgs, equipment.pm_due_report),
    Tool("lookup_error_code", "Look up a machine error/fault code: meaning, causes, immediate action, safety flag and the fault procedure ID. Pass equipment_id to check the code fits the machine.", ErrorCodeArgs, error_codes.lookup_error_code),
    Tool("list_error_codes", "List error codes, filtered by equipment type or safety-critical flag.", ListCodesArgs, error_codes.list_error_codes),
    Tool("list_documents", "List policies, SOPs and fault procedures, optionally by source (safety/maintenance/quality) or doc_type.", ListDocsArgs, docs.list_documents),
    Tool("get_document", "Get the full text of a document by ID, e.g. SOP-SAF-001 or FP-PRS-002.", DocIdArgs, docs.get_document),
    Tool("search_documents", "Keyword search across policies, SOPs and procedures; returns sections with snippets.", SearchDocsArgs, docs.search_documents),
    Tool("get_compliance", "Look up regulatory/standard requirements (OSHA, ISO) and the plant's compliance status.", ComplianceArgs, compliance.get_compliance),
    Tool("get_inspection_spec", "Get the inspection specification and limits for a part number.", PartArgs, quality.get_inspection_spec),
    Tool("check_measurement", "Check a measured value against a part characteristic's limits and recommend an action.", MeasureArgs, quality.check_measurement),
    Tool("calculate_cpk", "Compute process capability (Cpk) from a list of measurements for a part characteristic.", CpkArgs, quality.calculate_cpk),
    Tool("create_work_order", "Draft a maintenance work order. It is saved as pending_approval and needs supervisor approval before release.", CreateWOArgs, work_orders.create_work_order, writes=True),
    Tool("get_work_order", "Get a work order by ID.", WOIdArgs, work_orders.get_work_order),
    Tool("list_work_orders", "List work orders by status or equipment.", ListWOArgs, work_orders.list_work_orders),
    Tool("decide_work_order", "Approve or reject a pending work order (human approval step).", DecideWOArgs, work_orders.decide_work_order, writes=True),
]
TOOLS: dict[str, Tool] = {t.name: t for t in _TOOLS}


def list_tool_specs() -> list[dict]:
    return [t.spec() for t in _TOOLS]


def invoke(name: str, args: dict | None = None) -> Any:
    """Validate args against the tool schema and run it. Raises ToolError on any failure."""
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError("NOT_FOUND", f"Unknown tool '{name}'. Available: {sorted(TOOLS)}.")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise invalid("Tool arguments must be a JSON object.")
    try:
        parsed = tool.args.model_validate(args)
    except ValidationError as e:
        detail = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'input'}: {x['msg']}" for x in e.errors())
        raise invalid(detail)
    return tool.fn(**parsed.model_dump())


def safe_invoke(name: str, args: dict | None = None) -> dict:
    """Never raises: returns {"ok": True, "data": ...} or {"ok": False, "error": {code, message}}."""
    try:
        return {"ok": True, "data": invoke(name, args)}
    except ToolError as e:
        return {"ok": False, "error": e.to_dict()}
    except Exception as e:  # defensive: tools must not crash the agent loop
        return {"ok": False, "error": {"code": "INTERNAL_ERROR", "message": f"{type(e).__name__}: {e}"}}


def to_langchain_tools(include_writes: bool = True) -> list:
    """LangChain StructuredTools for the agent node. Each returns a JSON string, errors included."""
    from langchain_core.tools import StructuredTool

    out = []
    for t in _TOOLS:
        if t.writes and not include_writes:
            continue

        def _run(_n=t.name, **kwargs):
            return json.dumps(safe_invoke(_n, kwargs), default=str)

        out.append(StructuredTool.from_function(func=_run, name=t.name, description=t.description, args_schema=t.args))
    return out
