"""Policy / SOP / procedure document catalogue (markdown with front matter)."""
import re
from functools import lru_cache

from .errors import invalid, not_found
from .store import data_dir, norm_id

SOURCES = ("safety", "maintenance", "quality")
_SECTION = re.compile(r"^(#{1,3}) +(.+?) *$", re.M)


def _parse(path) -> dict:
    text = path.read_text(encoding="utf-8")
    meta, body = {}, text
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            for line in text[4:end].splitlines():
                if ": " in line:
                    k, v = line.split(": ", 1)
                    meta[k.strip()] = v.strip()
            body = text[end + 5:]
    meta.setdefault("doc_id", path.stem.split("_")[0])
    meta.setdefault("title", meta["doc_id"])
    meta.setdefault("source", path.parent.name)
    return {**meta, "path": f"{path.parent.name}/{path.name}", "body": body.strip()}


@lru_cache(maxsize=1)
def _catalog() -> dict[str, dict]:
    docs = {}
    for src in SOURCES:
        for p in sorted((data_dir() / src).glob("*.md")):
            d = _parse(p)
            docs[d["doc_id"].upper()] = d
    return docs


def clear_cache() -> None:
    _catalog.cache_clear()


def _summary(d: dict) -> dict:
    return {k: d.get(k) for k in ("doc_id", "title", "source", "doc_type", "version", "effective", "equipment_type", "error_codes", "status", "superseded_by")
            if d.get(k) is not None}


def sections(doc: dict) -> list[dict]:
    """Split a body into (heading, text) sections on '#', '##' and '###' headings."""
    body = doc["body"]
    marks = list(_SECTION.finditer(body))
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        out.append({"section": m.group(2), "text": body[m.end():end].strip()})
    return out


def list_documents(source: str | None = None, doc_type: str | None = None) -> dict:
    if source is not None and source not in SOURCES:
        raise invalid(f"source must be one of {list(SOURCES)}.")
    rows = [_summary(d) for d in _catalog().values()
            if (not source or d["source"] == source) and (not doc_type or d.get("doc_type") == doc_type)]
    return {"count": len(rows), "documents": rows}


def get_document(doc_id: str) -> dict:
    key = norm_id(doc_id, "doc_id")
    d = _catalog().get(key)
    if not d:
        raise not_found("Document", key)
    return {**_summary(d), "path": d["path"], "text": d["body"], "sections": [s["section"] for s in sections(d)]}


def search_documents(query: str, source: str | None = None, limit: int = 5) -> dict:
    """Keyword fallback search (the RAG owner supplies semantic retrieval)."""
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
        raise invalid("query must be 2-200 characters.")
    if source is not None and source not in SOURCES:
        raise invalid(f"source must be one of {list(SOURCES)}.")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 20:
        raise invalid("limit must be an integer from 1 to 20.")
    terms = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if len(t) > 2] or [query.strip().lower()]
    hits = []
    for d in _catalog().values():
        if source and d["source"] != source:
            continue
        for s in sections(d):
            hay = f"{d['title']} {s['section']} {s['text']}".lower()
            score = sum(hay.count(t) for t in terms) + 3 * sum(t in s["section"].lower() for t in terms)
            if score:
                hits.append({"doc_id": d["doc_id"], "title": d["title"], "source": d["source"],
                             "section": s["section"], "snippet": s["text"][:300], "score": score,
                             **({"status": d["status"]} if d.get("status") else {})})
    hits.sort(key=lambda h: h["score"], reverse=True)
    return {"query": query, "count": len(hits[:limit]), "results": hits[:limit]}
