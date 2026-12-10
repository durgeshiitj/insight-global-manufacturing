import json
import logging
import threading
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from sse_starlette.sse import EventSourceResponse

from . import memory
from .api.routes import router as plant_router
from .config import settings
from .graph.build import build_graph
from .graph.llm import backend, llm_available
from .rag import get_index
from .schemas import ChatRequest, ErrorBody, ResumeRequest

log = logging.getLogger("plant.api")
RECURSION_LIMIT = 40  # hard backstop under the explicit tool/time budgets


@asynccontextmanager
async def lifespan(app: FastAPI):
    saver_cm = None
    try:  # durable thread memory + resumable approvals across restarts
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        saver_cm = AsyncSqliteSaver.from_conn_string(str(settings.store_dir / "threads.sqlite"))
        saver = await saver_cm.__aenter__()
    except Exception as e:
        log.warning("sqlite checkpointer unavailable (%s); using in-memory threads", e)
        saver_cm, saver = None, None
    app.state.graph = build_graph(saver)
    threading.Thread(target=get_index().ensure_ready, daemon=True).start()  # warm the embedder off the request path
    yield
    if saver_cm is not None:
        await saver_cm.__aexit__(None, None, None)


app = FastAPI(title="Floor Supervisor Assistant", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","), allow_methods=["*"], allow_headers=["*"])
app.include_router(plant_router)


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content=ErrorBody(code=code, message=message).model_dump())


@app.exception_handler(RequestValidationError)
async def _validation(_, exc: RequestValidationError):
    msg = "; ".join(f"{'.'.join(map(str, e['loc'][1:]))}: {e['msg']}" for e in exc.errors())
    return _err(422, "INVALID_INPUT", msg)


_HTTP_CODES = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 409: "CONFLICT", 422: "INVALID_INPUT"}


@app.exception_handler(StarletteHTTPException)
async def _http(_, exc: StarletteHTTPException):
    """Unmatched routes and framework errors use the shared ErrorBody too (not {"detail": ...})."""
    code = _HTTP_CODES.get(exc.status_code, "INTERNAL_ERROR" if exc.status_code >= 500 else "BAD_REQUEST")
    msg = exc.detail if isinstance(exc.detail, str) else "Request failed."
    return _err(exc.status_code, code, "No such endpoint." if exc.status_code == 404 and msg == "Not Found" else msg)


def _sse(event: str, data: dict) -> dict:
    return {"event": event, "data": json.dumps(data, default=str)}


# ---------------------------------------------------------------- health / catalogue / memory
@app.get("/api/health")
def health():
    st = get_index().stats()
    return {
        "llm": "ok" if llm_available() else "missing_api_key",
        "llm_backend": backend() or "none",
        "vectorstore": "warming" if not st["ready"] else "degraded" if st["degraded"] else "ok",
        "chunks": st["chunks"],
    }


@app.get("/api/sources")
def sources():
    return get_index().ensure_ready().stats()


@app.get("/api/memory/{user_id}")
def get_memory(user_id: str):
    return {"user_id": user_id, "facts": memory.list_facts(user_id)}


@app.delete("/api/memory/{user_id}/{key}")
def delete_memory(user_id: str, key: str):
    if not memory.delete_fact(user_id, key):
        return _err(404, "NOT_FOUND", f"No remembered fact '{key}'.")
    return {"deleted": key}


# ---------------------------------------------------------------- chat
async def _drive(graph, graph_input, cfg):
    """Run the graph, yielding (event, data) as nodes finish, then the interrupt (if any) and `final`."""
    async for chunk in graph.astream(graph_input, cfg, stream_mode="updates"):
        for node, upd in chunk.items():
            if node == "__interrupt__" or not isinstance(upd, dict):
                continue
            for ev in upd.get("trace") or []:
                if ev.get("type") != "_reset":
                    yield ev["type"], ev
    snap = await graph.aget_state(cfg)
    paused = [it for task in snap.tasks for it in task.interrupts]
    if paused:  # contract: no `final` until a human decides; the guarded draft rides on the interrupt
        yield "interrupt", {**paused[0].value, "thread_id": cfg["configurable"]["thread_id"]}
        return
    answer = (snap.values or {}).get("answer")
    if answer is None:
        raise RuntimeError("graph finished without an answer")
    yield "final", answer


@app.post("/api/chat")
async def chat(req: ChatRequest):
    thread_id = req.thread_id or str(uuid.uuid4())
    cfg = {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}
    graph = app.state.graph

    async def stream():
        yield _sse("thread", {"thread_id": thread_id})
        try:
            msg = HumanMessage(content=req.message, id=uuid.uuid4().hex)
            async for ev, data in _drive(graph, {"messages": [msg], "user_id": req.user_id}, cfg):
                yield _sse(ev, data)
        except Exception as e:
            log.exception("chat turn failed")
            yield _sse("error", {"code": "INTERNAL_ERROR", "message": "The assistant hit an unexpected problem. Please retry."})

    return EventSourceResponse(stream())


@app.post("/api/resume")
@app.post("/api/chat/resume")
async def resume(req: ResumeRequest):
    """Human decision on a paused action. Returns JSON {decision, work_order_created, work_order, final}."""
    graph = app.state.graph
    cfg = {"configurable": {"thread_id": req.thread_id}, "recursion_limit": RECURSION_LIMIT}
    snap = await graph.aget_state(cfg)
    pending = [it for t in snap.tasks for it in t.interrupts]
    if not snap.values:
        return _err(404, "NOT_FOUND", f"Unknown thread '{req.thread_id}'.")
    if not pending:
        return _err(409, "CONFLICT", "Nothing is awaiting approval on this thread.")
    if all(it.value.get("interrupt_id") != req.interrupt_id for it in pending):
        return _err(404, "NOT_FOUND", f"Unknown interrupt '{req.interrupt_id}'.")
    try:
        out = await graph.ainvoke(Command(resume={"decision": req.decision, "edits": req.edits}), cfg)
    except Exception:
        log.exception("resume failed")
        return _err(500, "INTERNAL_ERROR", "Could not apply the decision.")
    body = {"thread_id": req.thread_id, "decision": req.decision, "work_order": out.get("work_order"),
            "final": out.get("answer") or {}}
    if out.get("outcome") == "approved":  # key is present only when something was actually created
        body["work_order_created"] = True
    return body
