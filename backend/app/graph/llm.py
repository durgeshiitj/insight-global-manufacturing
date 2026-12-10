"""LLM access. Two interchangeable backends behind the same tiny interface the graph uses
(`bind_tools`, `invoke`, `with_structured_output`):

  api : langchain-anthropic ChatAnthropic (needs ANTHROPIC_API_KEY): real Messages-API tool_use blocks.
  cli : the native `claude` CLI in headless mode (`claude -p`), using the user's existing Claude login.
        No API key. Tool calling is *structured*: every call is constrained by --json-schema to
        {text, tool_calls:[{name,args}]}; the graph (not the CLI) executes the tools, so allow-lists,
        budgets and human approval are unchanged. Built-in CLI tools are disabled (--tools "").
"""
import json
import logging
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage

from ..config import settings

log = logging.getLogger("plant.llm")


# ---------------------------------------------------------------- backend selection
def _cli_path() -> str | None:
    if settings.claude_cli_path:
        return settings.claude_cli_path if Path(settings.claude_cli_path).exists() else None
    found = shutil.which("claude")
    if not found:
        return None
    p = Path(found)
    if p.suffix.lower() in (".cmd", ".bat", ".ps1"):  # npm shim: mangles quotes in args -> use the native exe beside it
        exe = p.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        return str(exe) if exe.exists() else None
    return found


def backend() -> str | None:
    mode = settings.llm_backend
    if mode == "none":
        return None
    if mode in ("auto", "api") and settings.anthropic_api_key:
        return "api"
    if mode in ("auto", "cli") and _cli_path():
        return "cli"
    return None


def llm_available() -> bool:
    return backend() is not None


def text_of(content) -> str:
    """Flatten Anthropic content (str or list of blocks) to plain text."""
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


# ---------------------------------------------------------------- CLI backend
class ChatClaudeCLI:
    """Minimal chat-model facade over `claude -p`. Stateless: each call carries the whole transcript."""

    def __init__(self, model: str, tools: list | None = None):
        self.model, self.tools = model, tools or []

    # -- langchain-like surface used by the graph
    def bind_tools(self, tools):
        return ChatClaudeCLI(self.model, list(tools))

    def with_structured_output(self, schema_cls):
        return _StructuredCLI(self, schema_cls)

    def invoke(self, messages: list[AnyMessage]) -> AIMessage:
        system, transcript = self._render(messages)
        out = self._run(system, transcript, self._output_schema())
        text = str(out.get("text") or "")
        calls = [{"name": c["name"], "args": c.get("args") or {}, "id": f"cli_{uuid.uuid4().hex[:10]}", "type": "tool_call"}
                 for c in (out.get("tool_calls") or []) if isinstance(c, dict) and c.get("name")]
        return AIMessage(content=text, tool_calls=calls)

    # -- internals
    def _output_schema(self) -> dict:
        names = [t.name for t in self.tools]
        call = {"type": "object", "properties": {"name": {"type": "string", **({"enum": names} if names else {})},
                                                 "args": {"type": "object"}}, "required": ["name", "args"]}
        return {"type": "object", "properties": {"text": {"type": "string"},
                                                 "tool_calls": {"type": "array", "items": call, **({} if names else {"maxItems": 0})}},
                "required": ["text", "tool_calls"]}

    def _tool_protocol(self) -> str:
        if not self.tools:
            return "\n\nRespond with JSON: {\"text\": <your answer>, \"tool_calls\": []}."
        catalog = [{"name": t.name, "description": t.description, "arguments_schema": t.args_schema.model_json_schema()} for t in self.tools]
        return (
            "\n\n## Tool protocol\nYou reply ONLY with JSON {\"text\": string, \"tool_calls\": [{\"name\": string, \"args\": object}]}.\n"
            "- To use tools, list the calls in tool_calls (text may be empty). You will receive their results next turn as 'Tool result' lines. Never invent a tool result.\n"
            "- When you have what you need, set tool_calls to [] and put the final answer in text.\n"
            "- Only call tools from this list, with arguments that match the schema exactly:\n" + json.dumps(catalog, indent=1)
        )

    @staticmethod
    def _render(messages: list[AnyMessage]) -> tuple[str, str]:
        system, lines, names = [], [], {}
        for m in messages:
            if isinstance(m, SystemMessage):
                system.append(text_of(m.content))
            elif isinstance(m, HumanMessage):
                lines.append(f"User: {text_of(m.content)}")
            elif isinstance(m, ToolMessage):
                lines.append(f"Tool result ({names.get(m.tool_call_id, 'tool')}): {text_of(m.content)}")
            elif isinstance(m, AIMessage):
                if text_of(m.content).strip():
                    lines.append(f"Assistant: {text_of(m.content)}")
                for c in m.tool_calls or []:
                    names[c["id"]] = c["name"]
                    lines.append(f"Assistant called tool {c['name']} with {json.dumps(c['args'])}")
        return "\n\n".join(system), "\n".join(lines) + "\nAssistant:"

    def _run(self, system: str, transcript: str, schema: dict) -> dict:
        exe = _cli_path()
        if not exe:
            raise RuntimeError("claude CLI not found")
        workdir = Path(tempfile.gettempdir()) / "plant-claude-cli"  # empty dir: no CLAUDE.md / project memory is picked up
        workdir.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8", dir=workdir) as f:
            f.write(system + self._tool_protocol())  # via file: avoids the Windows command-line length limit
            sysfile = f.name
        cmd = [exe, "-p", "--output-format", "json", "--tools", "", "--no-session-persistence", "--model", self.model,
               "--system-prompt-file", sysfile, "--json-schema", json.dumps(schema)]
        try:
            r = subprocess.run(cmd, input=transcript, capture_output=True, text=True, encoding="utf-8",
                               timeout=settings.cli_timeout_s, cwd=workdir, env={**os.environ, "NO_COLOR": "1"})
        finally:
            Path(sysfile).unlink(missing_ok=True)
        try:
            payload = json.loads(r.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"claude CLI returned non-JSON (exit {r.returncode}): {(r.stderr or r.stdout)[:300]}")
        if payload.get("is_error") or r.returncode != 0:
            raise RuntimeError(f"claude CLI error: {str(payload.get('result') or payload.get('subtype'))[:300]}")
        out = payload.get("structured_output")
        if not isinstance(out, dict):
            try:
                out = json.loads(payload.get("result") or "")
            except (TypeError, json.JSONDecodeError):
                out = {"text": str(payload.get("result") or ""), "tool_calls": []}
        log.info("claude cli: model=%s api_ms=%s cost=$%s", self.model, payload.get("duration_api_ms"), payload.get("total_cost_usd"))
        return out


class _StructuredCLI:
    """with_structured_output(PydanticModel) for the CLI backend."""

    def __init__(self, base: ChatClaudeCLI, schema_cls):
        self.base, self.schema_cls = base, schema_cls

    def invoke(self, messages):
        system, transcript = ChatClaudeCLI._render(messages)
        out = self.base._run(system + "\n\nRespond with JSON matching the schema only.", transcript, self.schema_cls.model_json_schema())
        return self.schema_cls.model_validate(out)


# ---------------------------------------------------------------- factory
_cache: dict = {}


def chat_model(kind: str = "agent"):
    """kind: 'agent' (reasoning + tools) or 'fast' (router / query rewriting)."""
    be = backend()
    key = (be, kind, settings.agent_model, settings.fast_model)
    if key not in _cache:
        model = settings.agent_model if kind == "agent" else settings.fast_model
        if be == "api":
            from langchain_anthropic import ChatAnthropic

            _cache[key] = ChatAnthropic(model=model, api_key=settings.anthropic_api_key, temperature=0,
                                        max_tokens=1500 if kind == "agent" else 400, timeout=settings.llm_timeout_s, max_retries=1)
        elif be == "cli":
            _cache[key] = ChatClaudeCLI(model)
        else:
            raise RuntimeError("no LLM backend configured")
    return _cache[key]
