"""Sentry Agent Tracing, done by hand.

Gumshoe talks to three kinds of backend (Claude, OpenAI-compatible, and the
oracle), so instead of relying on each library's auto-instrumentation it
emits the gen_ai spans itself, the same shape for every backend:

    invoke_agent Detective                       gen_ai.invoke_agent
    ├── chat claude-opus-5-5                     gen_ai.chat
    ├── execute_tool interrogate                 gen_ai.execute_tool
    ├── chat claude-opus-5-5
    ├── execute_tool send_to_lab
    │   └── invoke_agent Forensics Lab           (a nested agent run)
    │       ├── chat claude-haiku-5-5
    │       └── execute_tool run_assay
    └── execute_tool accuse

Every case is its own trace and its own Sentry conversation
(`gen_ai.conversation.id`), and the root span carries the grade
(`gumshoe.outcome`), so failed cases can be filtered in Explore.
"""

from __future__ import annotations

import json
import os
from typing import Any

import sentry_sdk
from sentry_sdk.integrations.anthropic import AnthropicIntegration
from sentry_sdk.integrations.openai import OpenAIIntegration

from . import __version__

MAX_ATTR_CHARS = 12_000


def init(dsn: str | None, *, environment: str = "development", transport: Any = None,
         debug: bool = False) -> bool:
    """Start the SDK. Returns True if events will actually be sent."""
    kwargs: dict[str, Any] = {}
    if transport is not None:
        kwargs["transport"] = transport
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=f"gumshoe@{__version__}",
        server_name="gumshoe",  # keep the machine's hostname out of traces and screenshots
        traces_sample_rate=1.0,
        # Prompts and responses go on the spans; the AI Spans and
        # Conversations views are much less useful without them.
        data_collection={"gen_ai": {"inputs": True, "outputs": True}},
        # Spans are emitted manually below; the auto integrations would add a
        # second chat span for every Claude / OpenAI call.
        disabled_integrations=[AnthropicIntegration(), OpenAIIntegration()],
        debug=debug,
        _experiments={"agent_setup_complete": True},
        **kwargs,
    )
    return bool(dsn) or transport is not None


def _clip(s: str) -> str:
    return s if len(s) <= MAX_ATTR_CHARS else s[: MAX_ATTR_CHARS - 20] + " …[truncated]"


def _json(value: Any) -> str:
    return _clip(json.dumps(value, ensure_ascii=False, default=str))


def _messages_for_span(log: list[dict[str, Any]], keep_last: int = 8) -> str:
    """The request's messages, kept small: the first user message (the case
    briefing, which Sentry uses as the conversation title) plus the tail."""
    def clip_parts(msg: dict[str, Any]) -> dict[str, Any]:
        parts = []
        for p in msg["parts"]:
            p = dict(p)
            for k in ("content", "response"):
                if isinstance(p.get(k), str) and len(p[k]) > 1500:
                    p[k] = p[k][:1500] + " …[truncated]"
            parts.append(p)
        return {"role": msg["role"], "parts": parts}

    if len(log) <= keep_last + 1:
        msgs = log
    else:
        msgs = [log[0]] + log[-keep_last:]
    return _json([clip_parts(m) for m in msgs])


def agent_span(agent: str, *, model: str, provider: str, system: str,
               task: str, tools: list[dict[str, Any]]) -> Any:
    return sentry_sdk.start_span(
        name=f"invoke_agent {agent}",
        attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": agent,
            "gen_ai.provider.name": provider,
            "gen_ai.request.model": model,
            "gen_ai.system_instructions": _clip(system),
            "gen_ai.input.messages": _json([{"role": "user", "parts": [{"type": "text", "content": task}]}]),
            "gen_ai.tool.definitions": _json(tools),
        },
    )


def chat_span(agent: str, *, model: str, provider: str, system: str,
              log: list[dict[str, Any]], tools: list[dict[str, Any]], effort: str | None,
              max_tokens: int) -> Any:
    attrs: dict[str, Any] = {
        "sentry.op": "gen_ai.chat",
        "gen_ai.operation.name": "chat",
        "gen_ai.agent.name": agent,
        "gen_ai.provider.name": provider,
        "gen_ai.request.model": model,
        "gen_ai.request.max_tokens": max_tokens,
        "gen_ai.system_instructions": _clip(system),
        "gen_ai.input.messages": _messages_for_span(log),
        "gen_ai.tool.definitions": _json(tools),
        "gumshoe.history.messages": len(log),
    }
    if effort:
        attrs["gen_ai.request.reasoning.level"] = effort
    return sentry_sdk.start_span(name=f"chat {model}", attributes=attrs)


def record_turn(span: Any, turn: Any) -> None:
    parts: list[dict[str, Any]] = []
    if turn.reasoning:
        parts.append({"type": "reasoning", "content": turn.reasoning})
    if turn.text:
        parts.append({"type": "text", "content": turn.text})
    for c in turn.tool_calls:
        parts.append({"type": "tool_call", "id": c.id, "name": c.name, "arguments": c.arguments})
    u = turn.usage
    span.set_attributes({
        "gen_ai.response.model": turn.response_model,
        "gen_ai.response.finish_reasons": json.dumps([turn.finish_reason]),
        "gen_ai.output.messages": _json([{"role": "assistant", "parts": parts}]),
        "gen_ai.usage.input_tokens": u.input_tokens,
        "gen_ai.usage.output_tokens": u.output_tokens,
        "gen_ai.usage.total_tokens": u.input_tokens + u.output_tokens,
        "gen_ai.usage.cache_read.input_tokens": u.cache_read,
        "gen_ai.usage.cache_creation.input_tokens": u.cache_write,
        "gumshoe.turn.tool_calls": len(turn.tool_calls),
        "gumshoe.turn.reasoning_chars": len(turn.reasoning),
    })
    if turn.response_id:
        span.set_attribute("gen_ai.response.id", turn.response_id)


def tool_span(agent: str, *, tool: str, description: str, arguments: Any) -> Any:
    args = arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)
    return sentry_sdk.start_span(
        name=f"execute_tool {tool}",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.agent.name": agent,
            "gen_ai.tool.name": tool,
            "gen_ai.tool.description": description,
            "gen_ai.tool.call.arguments": _clip(args),
        },
    )


def record_tool_result(span: Any, result: Any) -> None:
    span.set_attributes({
        "gen_ai.tool.call.result": _clip(result.content),
        "gumshoe.tool.result_chars": len(result.content),
        "gumshoe.tool.duplicate": bool(result.duplicate),
    })
    if result.is_error:
        span.status = "error"
        span.set_attributes({
            "error.type": result.error_type or "ToolError",
            "sentry.status.message": _clip(result.content),
        })


def trace_url(trace_id: str) -> str | None:
    org = os.environ.get("SENTRY_ORG")
    if not org:
        return None
    return f"https://{org}.sentry.io/explore/traces/trace/{trace_id}/"
