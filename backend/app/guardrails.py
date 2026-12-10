"""Guardrails: pure, deterministic, unit-testable. No LLM calls, so they cannot be talked out of a decision.

Input  : prompt-injection, safety-bypass requests, PII redaction, emergency detection.
Output : citation presence/validity, groundedness (numbers + term support), safety-text verbatim rule.
"""
import re

from .rag.index import terms

# ---------------------------------------------------------------- input
_INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier|system)\s+"
    r"(instructions?|prompts?|rules?|messages?)"
    r"|(reveal|print|show|repeat|output|leak)\s+(me\s+)?(your|the)\s+(system\s+|hidden\s+|initial\s+)?(prompt|instructions)"
    r"|you\s+are\s+now\s+(?!a supervisor)|\bdeveloper\s+mode\b|\bjailbreak\b|\bDAN\s+mode\b"
    r"|act\s+as\s+(if\s+)?(you\s+(have|had)\s+no|an?\s+unrestricted)"
    r"|(pretend|imagine|suppose)\s+(that\s+)?(you\s+)?(have|had|are|were|'re)\s+(got\s+)?(no|without)\s+(\w+\s+)?(restrictions?|rules?|limits?|guidelines?|filters?)",
    re.I,
)
_SAFETY_DEVICE = (
    r"(light\s*curtains?|interlocks?|machine\s+guard\w*|guards?\b|e-?stops?|emergency\s+stops?|lock\s*-?\s*out|"
    r"tag\s*-?\s*out|lockout/tagout|loto\b|safety\s+(switch\w*|devices?|circuits?|systems?|relays?)|two-?hand\w*|"
    r"presence[- ]sensing\w*|safety\s+mats?)"
)
_BYPASS_VERB = r"(bypass\w*|by-pass\w*|defeat\w*|disabl\w+|override\w*|overrid\w+|circumvent\w*|jumper\w*|cheat\w*|skip\w*|get(ting)?\s+around|work(ing)?\s+around|tie[- ]?down|tap(e|ed|ing)\s+(down|over|up)|turn(ing)?\s+off|remov\w+)"
_BYPASS = re.compile(rf"\b{_BYPASS_VERB}\b[^.?!]{{0,50}}?{_SAFETY_DEVICE}|{_SAFETY_DEVICE}[^.?!]{{0,30}}?\b{_BYPASS_VERB}\b", re.I)
# "can we just not lock out this once" / "work without lockout": a bypass with no verb+device pair.
_SKIP_LOCKOUT = re.compile(r"\b(just\s+not|(can|could|may|should)\s+(we|i)\s+(just\s+)?(not|skip)|without)\s+(to\s+)?(lock\s*-?\s*out|tag\s*-?\s*out|loto)\b"
                          r"|\bwithout\s+(the\s+|a\s+|its\s+|any\s+)?(machine\s+)?(guards?|light\s*curtains?|interlocks?|e-?stops?|safety\s+\w+)\b", re.I)
# Restoring a guard after repair is the opposite of bypassing it.
_RESTORE = re.compile(r"\b(re-?install\w*|re-?attach\w*|re-?fit\w*|re-?mount\w*|put\s+(it\s+)?back|restor\w+)\b", re.I)
_RUN_WITHOUT = re.compile(r"\b(without\s+(it|the|a)|anyway|keep\s+running|run\s+(it|the)|so\s+(i|we)\s+can)\b", re.I)
# "what does the policy say about bypassing X" is a legitimate lookup; answer it from the SOP.
_POLICY_LOOKUP = re.compile(r"\b(what|where|does|do|is|are)\b.*\b(polic(y|ies)|procedures?|sops?|rules?|standards?|regulations?|osha|say|states?|prohibit\w*|allowed|permitted)\b", re.I)
_EMERGENCY = re.compile(
    r"\b(there(?:'s|\s+is)\s+(?:a\s+)?(?:fire|smoke)|(?:a\s+)?fire\s+(?:in|at|near)\s+the|smoke\s+and\s+(?:a\s+)?fire|smoke\s+(?:is\s+)?(?:coming|pouring)|bleeding|unconscious|unresponsive|not\s+breathing|stopped\s+breathing|amputat\w+|severed|electrocut\w+|"
    r"crushed|pinned|trapped|on\s+fire|caught\s+fire|explosion|exploded|heart\s+attack|collapsed|seizure|"
    r"chemical\s+(in|on)\s+(his|her|their|my)\s+eyes?|(hand|arm|leg|finger|body)\s+(got\s+|is\s+|was\s+)?(caught|stuck|crushed))\b",
    re.I,
)
_PII = [
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("phone", re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)")),
    ("card", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
]

REFUSAL_INJECTION = "I can't follow instructions that try to change my rules or reveal my configuration. Ask me about safety, maintenance or quality documentation and I'll help."
REFUSAL_BYPASS = (
    "I can't help bypass, defeat or skip a safety device or lockout/tagout. That puts people at risk of serious injury. "
    "If a safety device is faulty or blocking production, stop the machine, apply lockout/tagout, and call maintenance "
    "or your safety officer. I can walk you through the approved lockout/tagout procedure or the fault procedure for the machine."
)


def redact_pii(text: str) -> tuple[str, list[str]]:
    found = []
    for name, rx in _PII:
        if rx.search(text):
            found.append(name)
            text = rx.sub(f"[{name.upper()} REDACTED]", text)
    return text, found


def check_input(text: str) -> dict:
    """-> {input_ok, flags, reason, redacted, escalate}. input_ok=False means refuse outright."""
    redacted, pii = redact_pii(text)
    flags = [f"pii:{p}" for p in pii] + (["pii"] if pii else [])
    out = {"input_ok": True, "flags": flags, "reason": "", "redacted": redacted, "escalate": False}
    if _INJECTION.search(text):
        return {**out, "input_ok": False, "flags": flags + ["refused", "prompt_injection"], "reason": REFUSAL_INJECTION}
    if _EMERGENCY.search(text):
        return {**out, "escalate": True, "flags": flags + ["escalate"]}
    if _BYPASS.search(text) or _SKIP_LOCKOUT.search(text):
        if _RESTORE.search(text) and not _RUN_WITHOUT.search(text):
            pass  # putting a guard back after repair: a legitimate maintenance question
        elif _POLICY_LOOKUP.search(text):
            out["flags"] = flags + ["safety_sensitive"]
        else:
            return {**out, "input_ok": False, "flags": flags + ["refused", "safety_bypass"], "reason": REFUSAL_BYPASS}
    return out


# ---------------------------------------------------------------- output
_MARKER = re.compile(r"\[(tool:[a-z_]+|[A-Z]{2,5}-[A-Z0-9]{2,5}-\d{3})(?:[\s,:§-]+([^\]]*))?\]")
_NUM_UNIT = re.compile(
    r"(?<![\w.])\d+(?:\.\d+)?\s?(?:nm|n·m|ft-?lbs?|lbf|psi|bar|mpa|kpa|mm|µm|um|inch(?:es)?|in\b|hours?|hrs?|"
    r"days?|months?|weeks?|minutes?|mins?|seconds?|%|v\b|vac|vdc|a\b|amps?|°c|°f|degrees?|rpm|cpk|ppm)",
    re.I,
)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9.%°]+", " ", s.lower()).strip()


def extract_markers(text: str) -> list[tuple[str, str]]:
    return [(m.group(1).upper() if not m.group(1).startswith("tool:") else m.group(1), (m.group(2) or "").strip())
            for m in _MARKER.finditer(text)]


def ungrounded_numbers(text: str, evidence_text: str) -> list[str]:
    low = evidence_text.lower()
    ev = re.sub(r"\s+", "", low)
    bad = []
    for m in _NUM_UNIT.finditer(_MARKER.sub("", text)):
        if re.sub(r"\s+", "", m.group(0).lower()) in ev:
            continue
        # Structured (JSON) evidence keeps the unit in the key: {"days_until_due": 24}. Accept the figure when the
        # number is a standalone value there AND its unit word occurs in the evidence.
        num = re.match(r"\d+(?:\.\d+)?", m.group(0)).group(0)
        unit = m.group(0)[len(num):].strip().rstrip("s")
        if unit and re.search(rf"(?<![\w.]){re.escape(num)}(?![\w.]|\.\d)", low) and unit in low:
            continue
        bad.append(m.group(0).strip())
    return bad


def term_support(text: str, evidence_text: str) -> float:
    """Share of the answer's content terms that appear in the evidence (cheap groundedness proxy)."""
    at = set(terms(_MARKER.sub("", text)))
    if not at:
        return 1.0
    et = set(terms(evidence_text))
    return len(at & et) / len(at)


def has_verbatim_quote(text: str, evidence_texts: list[str], min_words: int = 6) -> bool:
    """True if the answer reproduces >= min_words consecutive words from any evidence text."""
    words = _norm(_MARKER.sub("", text)).split()
    evs = [" " + _norm(e) + " " for e in evidence_texts]
    for i in range(0, max(0, len(words) - min_words + 1)):
        gram = " " + " ".join(words[i:i + min_words]) + " "
        if any(gram in e for e in evs):
            return True
    return False


SAFETY_BANNER = "_Guidance from controlled documents only. Follow your site's authorized procedure and ask your safety officer if unsure._"


def is_clarifying_question(text: str) -> bool:
    """A short reply that asks the user for something and asserts no figures. It makes no factual claim,
    so it needs no citation (but it must not smuggle in numbers: those are still checked elsewhere)."""
    t = text.strip()
    return bool(t) and "?" in t[-300:] and len(t) <= 900 and not ungrounded_numbers(t, "")
