from .index import Index, get_index, terms


def retrieve(query: str, sources: list[str] | None = None, k: int = 5) -> list[dict]:
    """Public retrieval seam: gated, score-sorted hits {doc_id, section, text, score, source, ...}."""
    return get_index().search(query, sources, k)


__all__ = ["Index", "get_index", "retrieve", "terms"]
