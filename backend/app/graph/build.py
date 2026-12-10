"""Graph topology.

 START → input_guard ─┬─ refuse ─────────────────────────────────────────────┐
                      ├─ escalate (emergency, no LLM) ───────────────────────┤
                      └─ load_memory → router ─┬─ clarify ───────────────────┤
                                               ├─ abstain (out of scope) ────┤
                                               └─ retrieve → agent ⇄ tools   │
                                                        (bounded loop)       │
                                                   agent → output_guard ─┬───┤
                                                        pending write? → approval (interrupt) → output_guard
                                                                         └─ save_memory → END
"""
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from ..config import settings
from . import nodes
from .state import AgentState

NODES = ("input_guard", "refuse", "escalate", "load_memory", "router", "clarify", "abstain",
         "retrieve", "agent", "tools", "approval", "output_guard", "save_memory")


def after_guard(state: AgentState) -> str:
    g = state.get("guard") or {}
    if not g.get("input_ok", True):
        return "refuse"
    return "escalate" if g.get("escalate") else "load_memory"


def after_router(state: AgentState) -> str:
    r = state.get("route") or {}
    if r.get("needs_clarification") or r.get("confidence", 0.0) < settings.router_min_conf:
        return "clarify"
    return "retrieve" if r.get("sources") else "abstain"


def after_agent(state: AgentState) -> str:
    """The loop bound: tool rounds, total tool executions, and wall clock are all capped."""
    import time

    last = state["messages"][-1]
    if not getattr(last, "tool_calls", None):
        return "output_guard"
    over = (state.get("tool_iters", 0) >= settings.max_tool_iters
            or state.get("tool_calls_total", 0) >= settings.max_tool_iters
            or time.time() - state.get("started_at", time.time()) > settings.max_turn_seconds)
    return "output_guard" if over else "tools"


def after_output_guard(state: AgentState) -> str:
    return "approval" if state.get("pending_action") else "save_memory"


def build_graph(checkpointer=None):
    g = StateGraph(AgentState)
    for name in NODES:
        g.add_node(name, getattr(nodes, name))  # looked up at build time: tests may swap router/agent

    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", after_guard, ["refuse", "escalate", "load_memory"])
    g.add_edge("load_memory", "router")
    g.add_conditional_edges("router", after_router, ["clarify", "abstain", "retrieve"])
    g.add_edge("retrieve", "agent")
    g.add_conditional_edges("agent", after_agent, ["tools", "output_guard"])
    g.add_edge("tools", "agent")
    g.add_conditional_edges("output_guard", after_output_guard, ["approval", "save_memory"])
    g.add_edge("approval", "output_guard")
    g.add_edge("save_memory", END)
    for terminal in ("refuse", "escalate"):  # never remember anything from a refused or emergency turn
        g.add_edge(terminal, END)
    for soft in ("clarify", "abstain"):  # profile statements ("I supervise Line 3") land here and must be saved
        g.add_edge(soft, "save_memory")
    return g.compile(checkpointer=checkpointer or MemorySaver())
