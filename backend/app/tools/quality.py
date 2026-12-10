"""Inspection specs, measurement checks and process capability."""
import math
import statistics

from .errors import ToolError, invalid, not_found
from .store import load_json, norm_id


def _spec(part_number: str) -> dict:
    pn = norm_id(part_number, "part_number")
    for s in load_json("inspection_specs"):
        if s["part_number"] == pn:
            return s
    raise not_found("Part", pn)


def _limits(ch: dict) -> tuple[float | None, float | None]:
    if ch.get("nominal") is not None:
        return ch["nominal"] - ch["tol_minus"], ch["nominal"] + ch["tol_plus"]
    return ch.get("min"), ch.get("max")


def _characteristic(spec: dict, name: str) -> dict:
    if not isinstance(name, str) or not name.strip():
        raise invalid("characteristic is required.")
    key = name.strip().lower()
    for ch in spec["characteristics"]:
        if ch["name"] == key:
            return ch
    raise ToolError("NOT_FOUND", f"Characteristic '{name}' not found for {spec['part_number']}. "
                                 f"Known: {[c['name'] for c in spec['characteristics']]}.")


def _number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise invalid(f"{field} must be a finite number.")
    return float(value)


def get_inspection_spec(part_number: str) -> dict:
    s = _spec(part_number)
    chars = []
    for ch in s["characteristics"]:
        lo, hi = _limits(ch)
        chars.append({**ch, "lower_limit": lo, "upper_limit": hi})
    return {**s, "characteristics": chars}


def check_measurement(part_number: str, characteristic: str, value: float) -> dict:
    spec = _spec(part_number)
    ch = _characteristic(spec, characteristic)
    v = _number(value, "value")
    lo, hi = _limits(ch)
    in_spec = (lo is None or v >= lo) and (hi is None or v <= hi)
    # "near limit" = inside the band but within 10% of the tolerance width of a limit
    warn = False
    if in_spec and lo is not None and hi is not None:
        warn = min(v - lo, hi - v) < 0.1 * (hi - lo)
    if in_spec:
        action = "Within specification." + (" Close to a limit: check for drift or tool wear." if warn else "")
    else:
        action = ("Out of specification. Stop, contain parts since the last good check and tag them per SOP-QLT-004."
                  + (" This is a CRITICAL characteristic: notify Quality immediately." if ch["critical"] else ""))
    return {"part_number": spec["part_number"], "characteristic": ch["name"], "value": v, "unit": ch["unit"],
            "lower_limit": lo, "upper_limit": hi, "in_spec": in_spec, "near_limit": warn,
            "critical": ch["critical"], "recommended_action": action,
            "reference": "SOP-QLT-004" if not in_spec else None}


def calculate_cpk(part_number: str, characteristic: str, values: list[float]) -> dict:
    spec = _spec(part_number)
    ch = _characteristic(spec, characteristic)
    if not isinstance(values, list) or not 5 <= len(values) <= 1000:
        raise invalid("values must be a list of 5 to 1000 numbers.")
    xs = [_number(v, "values[]") for v in values]
    lo, hi = _limits(ch)
    if lo is None or hi is None:
        raise invalid(f"Cpk needs two-sided limits; '{ch['name']}' has only one limit.")
    mean, sd = statistics.fmean(xs), statistics.stdev(xs)
    if sd == 0:
        raise invalid("All values are identical (standard deviation 0); Cpk is undefined.")
    cpk = min((hi - mean) / (3 * sd), (mean - lo) / (3 * sd))
    need = spec["min_cpk"]
    verdict = ("capable" if cpk >= need else "marginal: 100% inspection or approved containment (SOP-QLT-003)"
               if cpk >= 1.0 else "not capable: 100% inspection and corrective action (SOP-QLT-003)")
    return {"part_number": spec["part_number"], "characteristic": ch["name"], "n": len(xs),
            "mean": round(mean, 5), "std_dev": round(sd, 5), "cpk": round(cpk, 3),
            "required_cpk": need, "verdict": verdict,
            "out_of_spec_count": sum(not (lo <= x <= hi) for x in xs)}
