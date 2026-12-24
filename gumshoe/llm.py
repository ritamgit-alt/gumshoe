"""Model backends behind one small interface.

* `anthropic`: Claude through the official Anthropic SDK.
* `ollama` / `openai`: any OpenAI-compatible endpoint (Ollama locally, or a
  hosted open-weight provider) through the `openai` package.
* `oracle`: no model at all. A scripted detective that already knows the
  answer, for checking the plumbing without spending tokens. Its token counts
  are made up, so its runs are never sent to Sentry (see cli.py).

Each backend keeps its own native message history (Claude's thinking blocks
have to be passed back unchanged) and, alongside it, a provider-neutral log
in the OpenTelemetry GenAI message shape, which is what goes on the spans.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from .tools import ToolResult, ToolSpec

# Models that accept the server-side refusal fallback (`fallbacks="default"`).
_FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5")


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Any          # parsed dict, or the raw string if it wasn't valid JSON
    raw_arguments: str


@dataclass
class Usage:
    input_tokens: int = 0       # total, including cache reads and writes
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0

    def __iadd__(self, other: "Usage") -> "Usage":
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read += other.cache_read
        self.cache_write += other.cache_write
        return self


@dataclass
class Turn:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    response_model: str
    response_id: str | None
    finish_reason: str
    reasoning: str = ""


@dataclass
class ChatConfig:
    model: str
    system: str
    tools: list[ToolSpec]
    strict_tools: bool = False
    prompt_cache: bool = False
    effort: str | None = None
    max_tokens: int = 16000


class Conversation:
    provider_name = "unknown"

    def __init__(self, cfg: ChatConfig):
        self.cfg = cfg
        self.log: list[dict[str, Any]] = []   # OTel-shaped history for spans

    # -- neutral log -------------------------------------------------------

    def _log_user(self, text: str) -> None:
        self.log.append({"role": "user", "parts": [{"type": "text", "content": text}]})

    def _log_assistant(self, turn: Turn) -> None:
        parts: list[dict[str, Any]] = []
        if turn.text:
            parts.append({"type": "text", "content": turn.text})
        for c in turn.tool_calls:
            parts.append({"type": "tool_call", "id": c.id, "name": c.name, "arguments": c.arguments})
        self.log.append({"role": "assistant", "parts": parts})

    def _log_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        self.log.append({
            "role": "tool",
            "parts": [{"type": "tool_call_response", "id": c.id, "response": r.content} for c, r in results],
        })

    def tool_definitions(self) -> list[dict[str, Any]]:
        return [{"type": "function", "name": t.name, "description": t.description,
                 "parameters": t.json_schema()} for t in self.cfg.tools]

    # -- to implement ------------------------------------------------------

    def add_user(self, text: str) -> None:
        raise NotImplementedError

    def step(self) -> Turn:
        raise NotImplementedError

    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Claude
# ---------------------------------------------------------------------------

class AnthropicConversation(Conversation):
    provider_name = "anthropic"

    def __init__(self, cfg: ChatConfig, client: Any):
        super().__init__(cfg)
        self.client = client
        self.messages: list[dict[str, Any]] = []
        self.tools = []
        for t in cfg.tools:
            d: dict[str, Any] = {"name": t.name, "description": t.description, "input_schema": t.json_schema()}
            if cfg.strict_tools:
                d["strict"] = True
            self.tools.append(d)

    def add_user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})
        self._log_user(text)

    def step(self) -> Turn:
        cfg = self.cfg
        kwargs: dict[str, Any] = dict(
            model=cfg.model, max_tokens=cfg.max_tokens, system=cfg.system,
            tools=self.tools, messages=self.messages,
        )
        if cfg.effort:
            kwargs["output_config"] = {"effort": cfg.effort}
        # Readable thinking summaries, so the trace shows *why* the agent acted.
        kwargs["thinking"] = {"type": "adaptive", "display": "summarized"}
        if cfg.prompt_cache:
            kwargs["cache_control"] = {"type": "ephemeral"}
        if cfg.model.startswith(_FALLBACK_MODELS):
            kwargs["betas"] = ["server-side-fallback-2026-07-01"]
            kwargs["fallbacks"] = "default"
        resp = self.client.beta.messages.create(**kwargs)

        # Pass every block back unchanged (thinking blocks included).
        self.messages.append({"role": "assistant", "content": resp.content})
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [
            ToolCall(b.id, b.name, b.input, json.dumps(b.input))
            for b in resp.content if b.type == "tool_use"
        ]
        u = resp.usage
        read = u.cache_read_input_tokens or 0
        write = u.cache_creation_input_tokens or 0
        usage = Usage(input_tokens=u.input_tokens + read + write, output_tokens=u.output_tokens,
                      cache_read=read, cache_write=write)
        reasoning = "\n".join(getattr(b, "thinking", "") or "" for b in resp.content if b.type == "thinking")
        turn = Turn(text, calls, usage, resp.model, resp.id, resp.stop_reason or "unknown", reasoning.strip())
        self._log_assistant(turn)
        return turn

    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": r.content, "is_error": r.is_error}
            for c, r in results
        ]})
        self._log_results(results)


# ---------------------------------------------------------------------------
# OpenAI-compatible (Ollama, hosted open-weight models)
# ---------------------------------------------------------------------------

class OpenAICompatConversation(Conversation):
    def __init__(self, cfg: ChatConfig, client: Any, provider_name: str):
        super().__init__(cfg)
        self.client = client
        self.provider_name = provider_name
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": cfg.system}]
        self.tools = [{"type": "function", "function": {
            "name": t.name, "description": t.description, "parameters": t.json_schema()}}
            for t in cfg.tools]

    def add_user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})
        self._log_user(text)

    def step(self) -> Turn:
        resp = self.client.chat.completions.create(
            model=self.cfg.model, messages=self.messages, tools=self.tools, tool_choice="auto",
        )
        choice = resp.choices[0]
        msg = choice.message
        calls = []
        for tc in msg.tool_calls or []:
            raw = tc.function.arguments or ""
            try:
                args: Any = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                args = raw
            calls.append(ToolCall(tc.id or f"call_{uuid.uuid4().hex[:8]}", tc.function.name, args, raw))
        assistant: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        if calls:
            assistant["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.raw_arguments}}
                for c in calls
            ]
        self.messages.append(assistant)
        u = resp.usage
        cached = 0
        if u is not None and getattr(u, "prompt_tokens_details", None):
            cached = getattr(u.prompt_tokens_details, "cached_tokens", 0) or 0
        usage = Usage(input_tokens=(u.prompt_tokens if u else 0) or 0,
                      output_tokens=(u.completion_tokens if u else 0) or 0, cache_read=cached)
        extra = getattr(msg, "model_extra", None) or {}
        reasoning = extra.get("reasoning") or extra.get("reasoning_content") or ""
        turn = Turn(msg.content or "", calls, usage, resp.model or self.cfg.model,
                    getattr(resp, "id", None), choice.finish_reason or "unknown", reasoning.strip())
        self._log_assistant(turn)
        return turn

    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        for c, r in results:
            self.messages.append({"role": "tool", "tool_call_id": c.id, "content": r.content})
        self._log_results(results)


# ---------------------------------------------------------------------------
# Oracle (no model, for plumbing checks)
# ---------------------------------------------------------------------------

class OracleConversation(Conversation):
    """Follows a fixed plan using the case's answer. Token counts are estimates."""

    provider_name = "oracle"

    def __init__(self, cfg: ChatConfig, case: Any, role: str):
        super().__init__(cfg)
        self.case = case
        self.role = role
        self.plan: list[tuple[str, dict[str, Any]]] | None = None
        self.chars = len(cfg.system)
        self.n = 0

    def add_user(self, text: str) -> None:
        self._log_user(text)
        self.chars += len(text)
        if self.plan is None:
            self.plan = self._make_plan(text)

    def _make_plan(self, task: str) -> list[tuple[str, dict[str, Any]]]:
        c = self.case
        if self.role == "lab":
            item = next((i for i in sorted(c.items, key=len, reverse=True) if i in task), None)
            assays = {"victim's clothing": ["fibers"], "ash sample": ["ash"]}.get(item or "", ["blood", "fingerprints"])
            return [("run_assay", {"item": item or "?", "assay": a}) for a in assays]
        plan: list[tuple[str, dict[str, Any]]] = [("interrogate", {"suspect": s}) for s in c.suspects]
        plan.append(("inspect_room", {"room": c.murder_room}))
        plan.append(("inspect_room", {"room": c.weapon_room}))
        plan.append(("send_to_lab", {"item": "victim's clothing", "request": "fibres?"}))
        plan.append(("send_to_lab", {"item": c.weapon, "request": "blood and prints"}))
        if any(t.name == "open_case_file" for t in self.cfg.tools):
            plan.append(("open_case_file", {}))
        if c.tied and any(t.name == "leave_open" for t in self.cfg.tools):
            plan.append(("leave_open", {"suspect_1": c.culprit, "suspect_2": c.double, "reasoning": "oracle"}))
        else:
            plan.append(("accuse", {"suspect": c.culprit, "weapon": c.weapon, "reasoning": "oracle"}))
        return plan

    def step(self) -> Turn:
        assert self.plan is not None
        self.n += 1
        if self.plan:
            name, args = self.plan.pop(0)
            calls = [ToolCall(f"call_{self.n}", name, args, json.dumps(args))]
            text = ""
            finish = "tool_use"
        else:
            calls, text, finish = [], "Report: see assay results above.", "end_turn"
        usage = Usage(input_tokens=self.chars // 4, output_tokens=40)
        turn = Turn(text, calls, usage, "oracle", None, finish)
        self._log_assistant(turn)
        return turn

    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        self.chars += sum(len(r.content) for _, r in results)
        self._log_results(results)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

@dataclass
class Backend:
    provider: str
    base_url: str | None = None
    _client: Any = field(default=None, repr=False)

    def client(self) -> Any:
        if self._client is None:
            if self.provider == "anthropic":
                import anthropic
                self._client = anthropic.Anthropic()
            elif self.provider in ("ollama", "openai"):
                from openai import OpenAI
                if self.provider == "ollama":
                    url = self.base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")
                    self._client = OpenAI(base_url=url, api_key="ollama")
                else:
                    self._client = OpenAI(base_url=self.base_url or os.environ.get("OPENAI_BASE_URL"))
        return self._client

    def start(self, cfg: ChatConfig, *, case: Any = None, role: str = "detective") -> Conversation:
        if self.provider == "anthropic":
            return AnthropicConversation(cfg, self.client())
        if self.provider in ("ollama", "openai"):
            return OpenAICompatConversation(cfg, self.client(), self.provider)
        if self.provider == "oracle":
            return OracleConversation(cfg, case, role)
        raise ValueError(f"unknown provider {self.provider!r}")


def default_lab_model(provider: str, detective_model: str) -> str:
    """The smaller model the `cheap_lab` fix moves the lab to."""
    if provider == "anthropic":
        return "claude-haiku-5-5"
    return detective_model


_PRICES = {
    # $ per million tokens: input, output, cache read, cache write (5-minute TTL).
    # From Anthropic's published rates; Haiku's cache prices are assumed at
    # the usual 0.1x / 1.25x of input.
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}


def estimate_cost(model: str, usage: Usage) -> float | None:
    p = next((v for k, v in _PRICES.items() if re.match(re.escape(k) + r"\b", model)), None)
    if p is None:
        return None
    fresh = usage.input_tokens - usage.cache_read - usage.cache_write
    return (fresh * p[0] + usage.output_tokens * p[1] + usage.cache_read * p[2]
            + usage.cache_write * p[3]) / 1_000_000
