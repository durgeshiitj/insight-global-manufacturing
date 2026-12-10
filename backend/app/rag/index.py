"""Hybrid retrieval over the controlled documents.

Dense vectors (fastembed + Chroma, one collection per source) find candidates; an IDF-weighted
lexical coverage score re-ranks them AND gates them. The gate matters: with a small embedding
model, raw cosine similarity is compressed (relevant ~0.65-0.80, pure nonsense ~0.59), so a
cosine floor alone cannot make the system abstain. Query terms that appear nowhere in the
corpus ("flux capacitor") count as the strongest evidence that the corpus can't answer.

If the embedder cannot be loaded (offline), search degrades to lexical-only and says so.
"""
import hashlib
import logging
import math
import re
import threading

from ..config import settings
from ..tools import docs as catalog  # single source of truth for document parsing

log = logging.getLogger("plant.rag")

SOURCES = catalog.SOURCES
_STOP = set(
    "the a an and or of to in on at for with by from is are was were be been do does did can could should would "
    "what which who whom how when where why that this these those it its i we you our my me your their there "
    "about into than then so if as not no any all some need needs please tell give get have has had will "
    "much many also just very".split()
)
_GENERIC = set(
    "step steps rule rules say says said criteria criterion required requirement requirements before after during "
    "procedure procedures policy tell show explain right correct way".split()
)
_ASKS_STEPS = re.compile(r"\b(steps?|procedure|how (do|to|can|should)|process|sequence)\b", re.I)
_STEPS_HEADING = re.compile(r"procedure|steps|process|sequence|instructions", re.I)
_COV_MIN = 0.30  # a chunk must cover this share of the query's weighted terms
_COS_LO, _COS_HI = 0.45, 0.85  # empirical bge-small range, rescaled to 0..1
_MAX_CHUNK = 900


def _stem(t: str) -> str:
    for suf in ("ing", "ed", "es", "s", "ly"):
        if t.endswith(suf) and len(t) - len(suf) >= 3:
            t = t[: -len(suf)]
            break
    return t[:6]


def terms(text: str, query: bool = False) -> list[str]:
    """Lower-cased, stop-word-free tokens with a cheap suffix-strip + 6-char stemmer."""
    toks = [t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) > 2 and t not in _STOP]
    if query:  # generic ask-words ("steps", "requirements") are noise next to a real topic, but a query made only of them still means something
        toks = [t for t in toks if t not in _GENERIC] or toks
    return [_stem(t) for t in toks]


def _split(text: str) -> list[str]:
    if len(text) <= _MAX_CHUNK:
        return [text]
    parts, cur = [], ""
    for line in text.splitlines():
        if cur and len(cur) + len(line) > _MAX_CHUNK:
            parts.append(cur.strip())
            cur = ""
        cur += line + "\n"
    if cur.strip():
        parts.append(cur.strip())
    return parts


def build_chunks() -> list[dict]:
    catalog.clear_cache()
    out = []
    for d in catalog._catalog().values():
        if d.get("status") == "superseded":  # outdated revisions must never be retrieved as instructions
            continue
        for s in catalog.sections(d):
            if not s["text"]:
                continue
            for n, piece in enumerate(_split(s["text"])):
                out.append({
                    "id": f"{d['doc_id']}::{s['section']}::{n}",
                    "doc_id": d["doc_id"],
                    "title": d["title"],
                    "source": d["source"],
                    "doc_type": d.get("doc_type", ""),
                    "version": str(d.get("version", "")),
                    "section": s["section"],
                    "text": piece,
                    "safety_critical": d["source"] == "safety" or d.get("doc_type") == "safety_procedure",
                })
    return out


class Index:
    def __init__(self):
        self._lock = threading.Lock()
        self.ready = False
        self.degraded = False
        self.chunks: list[dict] = []
        self._by_id: dict[str, dict] = {}
        self._idf: dict[str, float] = {}
        self._max_idf = 1.0
        self._collections: dict = {}
        self._embedder = None
        self._chunk_terms: dict[str, set[str]] = {}

    # ---- lifecycle -------------------------------------------------------------
    def ensure_ready(self) -> "Index":
        if self.ready:
            return self
        with self._lock:
            if self.ready:
                return self
            self.chunks = build_chunks()
            self._by_id = {c["id"]: c for c in self.chunks}
            self._chunk_terms = {c["id"]: set(terms(f"{c['title']} {c['section']} {c['text']}")) for c in self.chunks}
            df: dict[str, int] = {}
            for ts in self._chunk_terms.values():
                for t in ts:
                    df[t] = df.get(t, 0) + 1
            n = len(self.chunks)
            self._idf = {t: math.log(1 + n / c) for t, c in df.items()}
            self._max_idf = math.log(1 + n)  # weight of a term seen nowhere in the corpus
            try:
                self._load_vectors()
            except Exception as e:  # offline / model download failed / chroma problem
                log.warning("vector index unavailable, lexical-only retrieval: %s", e)
                self.degraded = True
            self.ready = True
        return self

    def _load_vectors(self):
        import chromadb
        from fastembed import TextEmbedding

        self._embedder = self._embedder or TextEmbedding(settings.embed_model)  # reuse on reopen
        client = chromadb.PersistentClient(path=str(settings.store_dir / "chroma"))
        fp = hashlib.sha1(
            (settings.embed_model + "".join(c["id"] + c["text"] for c in self.chunks)).encode()
        ).hexdigest()
        for src in SOURCES:
            col = client.get_or_create_collection(f"docs_{src}", metadata={"hnsw:space": "cosine", "fp": fp})
            rows = [c for c in self.chunks if c["source"] == src]
            if (col.metadata or {}).get("fp") != fp or col.count() != len(rows):
                client.delete_collection(f"docs_{src}")
                col = client.create_collection(f"docs_{src}", metadata={"hnsw:space": "cosine", "fp": fp})
                if rows:
                    embs = list(self._embedder.embed([self._embed_text(c) for c in rows]))
                    col.add(
                        ids=[c["id"] for c in rows],
                        embeddings=[e.tolist() for e in embs],
                        metadatas=[{"doc_id": c["doc_id"], "section": c["section"], "source": src} for c in rows],
                    )
            self._collections[src] = col

    @staticmethod
    def _embed_text(c: dict) -> str:
        return f"{c['title']} - {c['section']}\n{c['text']}"[:1500]

    def chunk_count(self) -> int:
        """Cheap (no embedding): lets /health report size while the vectors are still warming."""
        return len(self.chunks) if self.chunks else len(build_chunks())

    def stats(self) -> dict:
        return {
            "ready": self.ready,
            "degraded": self.degraded,
            "chunks": self.chunk_count(),
            "by_source": {s: sum(1 for c in self.chunks if c["source"] == s) for s in SOURCES},
        }

    # ---- scoring ---------------------------------------------------------------
    def coverage(self, qterms: list[str], chunk_id: str) -> float:
        """IDF-weighted share of query terms present in the chunk; unseen terms weigh the most."""
        if not qterms:
            return 0.0
        have = self._chunk_terms[chunk_id]
        tot = hit = 0.0
        for t in set(qterms):
            w = self._idf.get(t, self._max_idf)
            tot += w
            if t in have:
                hit += w
        return hit / tot if tot else 0.0

    def _candidates(self, query: str, sources: list[str], n: int) -> dict[str, float | None]:
        """chunk_id -> dense cosine (None when running lexical-only)."""
        if self.degraded or not self._collections:
            return {c["id"]: None for c in self.chunks if c["source"] in sources}
        qv = next(iter(self._embedder.query_embed([query]))).tolist()
        try:
            return self._dense(qv, sources, n)
        except Exception as e:
            # Another process rebuilt the on-disk collections (or they were removed): our handles are stale.
            log.warning("vector store handle stale (%s); reopening", type(e).__name__)
            try:
                with self._lock:
                    self._load_vectors()
                return self._dense(qv, sources, n)
            except Exception as e2:  # still broken: answer this query lexically rather than failing the turn
                log.error("vector store unavailable after reopen (%s); lexical-only for this query", e2)
                return {c["id"]: None for c in self.chunks if c["source"] in sources}

    def _dense(self, qv: list, sources: list[str], n: int) -> dict[str, float | None]:
        out: dict[str, float | None] = {}
        for src in sources:
            col = self._collections.get(src)
            if col is None or col.count() == 0:
                continue
            res = col.query(query_embeddings=[qv], n_results=min(n, col.count()))
            for cid, dist in zip(res["ids"][0], res["distances"][0]):
                out[cid] = 1.0 - dist
        return out

    def search(self, query: str, sources: list[str] | None = None, k: int = 5,
               min_score: float | None = None, gate: bool = True, doc_id: str | None = None) -> list[dict]:
        """Ranked hits {doc_id,title,section,snippet,text,score,source,safety_critical,...}.
        With gate=True only hits that clear the coverage gate and min_score are returned."""
        self.ensure_ready()
        floor = settings.min_score if min_score is None else min_score
        srcs = [s for s in (sources or SOURCES) if s in SOURCES]
        qterms = terms(query, query=True)
        asks_steps = bool(_ASKS_STEPS.search(query))
        if not srcs or not qterms:
            return []
        if gate:  # query-level: mostly vocabulary the corpus has never seen -> it cannot answer this
            ws = {t: self._idf.get(t, self._max_idf) for t in set(qterms)}
            unseen = sum(w for t, w in ws.items() if t not in self._idf)
            if unseen / sum(ws.values()) > 0.5:
                return []
        hits = []
        for cid, cos in self._candidates(query, srcs, max(12, k * 3)).items():
            c = self._by_id[cid]
            if doc_id and c["doc_id"] != doc_id:
                continue
            cov = self.coverage(qterms, cid)
            dense = None if cos is None else min(1.0, max(0.0, (cos - _COS_LO) / (_COS_HI - _COS_LO)))
            score = cov if dense is None else 0.6 * dense + 0.4 * cov
            if asks_steps and _STEPS_HEADING.search(c["section"]):
                score = min(1.0, score + 0.12)  # "what are the steps" should prefer the Procedure section
            if gate and (cov < _COV_MIN or score < floor):
                continue
            hits.append({
                **{f: c[f] for f in ("doc_id", "title", "source", "section", "doc_type", "version", "safety_critical")},
                "chunk_id": cid,
                "text": c["text"],
                "snippet": c["text"][:400],
                "score": round(score, 3),
                "dense": None if cos is None else round(cos, 3),
                "coverage": round(cov, 3),
            })
        hits.sort(key=lambda h: h["score"], reverse=True)
        return hits[:k]

    def doc_chunks(self, doc_id: str) -> list[dict]:
        self.ensure_ready()
        return [c for c in self.chunks if c["doc_id"].upper() == doc_id.upper()]


_index = Index()


def get_index() -> Index:
    return _index
