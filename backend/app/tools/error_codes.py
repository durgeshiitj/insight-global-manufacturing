"""Fault / error-code lookup."""
from .errors import ToolError, invalid, not_found
from .store import load_json, norm_id


def lookup_error_code(code: str, equipment_id: str | None = None) -> dict:
    c = norm_id(code, "code")
    match = next((e for e in load_json("error_codes") if e["code"] == c), None)
    if not match:
        raise not_found("Error code", c)
    result = {**match, "warnings": []}
    if match["safety_critical"]:
        result["warnings"].append(
            "SAFETY CRITICAL: do not bypass the safety device or restart until the cause is found and function-tested."
        )
    if equipment_id:
        from .equipment import get_equipment  # local import avoids a cycle

        eq = get_equipment(equipment_id)
        result["equipment"] = {"id": eq["id"], "type": eq["type"], "status": eq["status"]}
        if eq["type"] != match["equipment_type"]:
            result["warnings"].append(
                f"Code {c} belongs to '{match['equipment_type']}' equipment but {eq['id']} is a '{eq['type']}'. Check the code."
            )
        if match.get("subtype") and eq.get("subtype") and match["subtype"] != eq["subtype"]:
            result["warnings"].append(
                f"Code {c} applies to {match['subtype']} presses only, but {eq['id']} is a {eq['subtype']} press. Check the code.")
        result["active_on_equipment"] = c in eq.get("open_faults", [])
    return result


def list_error_codes(equipment_type: str | None = None, safety_critical: bool | None = None) -> dict:
    if safety_critical is not None and not isinstance(safety_critical, bool):
        raise invalid("safety_critical must be true or false.")
    rows = [
        e for e in load_json("error_codes")
        if (not equipment_type or e["equipment_type"] == equipment_type.strip().lower())
        and (safety_critical is None or e["safety_critical"] == safety_critical)
    ]
    if equipment_type and not rows and safety_critical is None:
        types = sorted({e["equipment_type"] for e in load_json("error_codes")})
        raise ToolError("NOT_FOUND", f"No error codes for equipment type '{equipment_type}'. Known types: {types}.")
    return {"count": len(rows), "error_codes": [
        {k: e[k] for k in ("code", "equipment_type", "title", "severity", "safety_critical", "procedure_id")} for e in rows]}
