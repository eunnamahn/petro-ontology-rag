"""Minimal LLM clients (stdlib only) with tool-use support.

Backends:
- AnthropicClient: Messages API, key from ANTHROPIC_API_KEY.
- OllamaClient: local /api/chat (tool calls supported by recent Ollama builds).
- ScriptedClient: replays canned turns, for tests.

A client exposes `chat(system, messages, tools) -> Turn`, where Turn has text and tool calls.
The runner owns the tool loop, so every backend sees the same protocol.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class Turn:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None
    usage: dict[str, int] = field(default_factory=dict)
    stop_reason: str | None = None  # "max_tokens" / "length" means the answer was cut off
    model: str | None = None  # model id the backend reports, which may differ from the alias sent


TRUNCATED = {"max_tokens", "length"}


def _post(url: str, payload: dict, headers: dict, timeout: int = 120, retries: int = 4) -> dict:
    body = json.dumps(payload).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=body, headers={"content-type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 529) and attempt < retries:
                time.sleep(2 ** attempt * 3)
                continue
            raise RuntimeError(f"{url} -> HTTP {e.code}: {e.read()[:300]!r}") from e
        except urllib.error.URLError:
            if attempt < retries:
                time.sleep(2 ** attempt * 3)
                continue
            raise
    raise RuntimeError("unreachable")


class AnthropicClient:
    # Hidden reasoning counts against max_tokens: at 2048 one model lost 10% of its final answers.
    def __init__(self, model: str, temperature: float | None = None, max_tokens: int = 8192):
        self.key = os.environ.get("ANTHROPIC_API_KEY")
        if not self.key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set (put it in .env or a CI secret, never in code)")
        self.model, self.temperature, self.max_tokens = model, temperature, max_tokens
        self.base = os.environ.get("ANTHROPIC_API_URL", "https://api.anthropic.com")

    def chat(self, system: str, messages: list[dict], tools: list[dict] | None = None) -> Turn:
        payload: dict[str, Any] = {"model": self.model, "max_tokens": self.max_tokens,
                                   "system": system, "messages": messages}
        if self.temperature is not None:  # newer models reject temperature; sampling noise is
            payload["temperature"] = self.temperature  # handled by repeats instead
        if tools:
            payload["tools"] = tools
        out = _post(f"{self.base}/v1/messages", payload,
                    {"x-api-key": self.key, "anthropic-version": "2023-06-01"})
        text = "".join(b.get("text", "") for b in out["content"] if b["type"] == "text")
        calls = [ToolCall(b["id"], b["name"], b["input"]) for b in out["content"] if b["type"] == "tool_use"]
        return Turn(text, calls, raw=out["content"], usage=out.get("usage", {}),
                    stop_reason=out.get("stop_reason"), model=out.get("model"))

    # Anthropic message shapes for the tool loop
    @staticmethod
    def assistant_message(turn: Turn) -> dict:
        return {"role": "assistant", "content": turn.raw}

    @staticmethod
    def tool_results_message(results: list[tuple[ToolCall, str]]) -> dict:
        return {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": r} for c, r in results]}


class OllamaClient:
    def __init__(self, model: str, temperature: float = 0.0):
        self.model, self.temperature = model, temperature
        self.base = os.environ.get("OLLAMA_HOST", "http://localhost:11434")

    def chat(self, system: str, messages: list[dict], tools: list[dict] | None = None) -> Turn:
        payload: dict[str, Any] = {"model": self.model, "stream": False,
                                   "options": {"temperature": self.temperature},
                                   "messages": [{"role": "system", "content": system}, *messages]}
        if tools:
            payload["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
                for t in tools]
        out = _post(f"{self.base}/api/chat", payload, {}, timeout=600)
        msg = out["message"]
        calls = [ToolCall(f"call_{i}", c["function"]["name"], c["function"]["arguments"])
                 for i, c in enumerate(msg.get("tool_calls") or [])]
        return Turn(msg.get("content", ""), calls, raw=msg,
                    stop_reason=out.get("done_reason"), model=out.get("model"))

    @staticmethod
    def assistant_message(turn: Turn) -> dict:
        return turn.raw

    @staticmethod
    def tool_results_message(results: list[tuple[ToolCall, str]]) -> list[dict]:
        return [{"role": "tool", "content": r} for _, r in results]


class ScriptedClient:
    """Returns pre-written turns in order; records what it was sent."""

    def __init__(self, turns: list[Turn]):
        self.turns, self.sent = list(turns), []

    def chat(self, system: str, messages: list[dict], tools: list[dict] | None = None) -> Turn:
        self.sent.append({"system": system, "messages": list(messages), "tools": tools})
        return self.turns.pop(0)

    assistant_message = staticmethod(lambda turn: {"role": "assistant", "content": turn.text})
    tool_results_message = staticmethod(
        lambda results: {"role": "user", "content": json.dumps([r for _, r in results])})


def make_client(backend: str, model: str, max_tokens: int = 8192):
    if backend == "anthropic":
        return AnthropicClient(model, max_tokens=max_tokens)
    if backend == "ollama":
        return OllamaClient(model)
    raise ValueError(f"unknown backend {backend!r}")
