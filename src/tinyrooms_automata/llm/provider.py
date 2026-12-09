"""OpenAI-compatible async LLM client with OpenCode Go defaults and fallback models."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
import uuid

import httpx

from tinyrooms_automata.config import BotLLMOverride, LLMConfig
from .governor import LLMGovernor


class LLMError(RuntimeError):
    """Raised when an LLM request fails across all candidate models."""


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(slots=True)
class LLMResponse:
    model: str
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = ""
    usage: dict[str, Any] = field(default_factory=dict)


def _normalize_model_id(model: str, base_url: str) -> str:
    cleaned = model.strip()
    if "opencode.ai" in base_url:
        for prefix in ("opencode-go/", "opencode/"):
            if cleaned.startswith(prefix):
                return cleaned[len(prefix):]
    return cleaned


def _has_tool_history(messages: list[dict[str, Any]]) -> bool:
    return any(msg.get("role") == "tool" for msg in messages if isinstance(msg, dict))


def _flatten_tool_history(messages: list[dict[str, Any]], *, note_limit: int = 1200) -> list[dict[str, Any]]:
    """Rewrite structured tool-call history as plain text for models that reject it."""

    base: list[dict[str, Any]] = []
    notes: list[str] = []
    pending: dict[str, tuple[str, str]] = {}
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "assistant" and message.get("tool_calls"):
            for call in message.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                function = call.get("function") or {}
                pending[str(call.get("id") or "")] = (
                    str(function.get("name") or "tool"),
                    str(function.get("arguments") or "{}"),
                )
            content = str(message.get("content") or "").strip()
            if content:
                base.append({"role": "assistant", "content": content})
            continue
        if role == "tool":
            name, arguments = pending.get(str(message.get("tool_call_id") or ""), ("tool", "{}"))
            result = str(message.get("content") or "")
            if len(result) > note_limit:
                result = result[:note_limit] + "…"
            notes.append(f"- {name}({arguments}) -> {result}")
            continue
        base.append(dict(message))
    if notes:
        joined = "\n".join(notes)
        if len(joined) > 6000:
            joined = joined[-6000:]
        base.append(
            {
                "role": "user",
                "content": (
                    "Tool results so far:\n"
                    + joined
                    + "\nContinue the turn by calling the next tool, or reply with content."
                ),
            }
        )
    return base


class LLMClient:
    """Async OpenAI Chat Completions client supporting tool calling and fallback models."""

    def __init__(
        self,
        config: LLMConfig,
        governor: LLMGovernor | None = None,
        override: BotLLMOverride | None = None,
    ) -> None:
        self.base_url = ((override.base_url if override and override.base_url else None) or config.base_url).rstrip("/")
        self.primary_model = (override.model if override and override.model else None) or config.model
        self.fallback_models = list(config.fallback_models)
        self.api_key = (override.api_key if override and override.api_key else None) or config.resolve_api_key()
        self.temperature = (
            override.temperature if override and override.temperature is not None else config.temperature
        )
        self.max_tokens = (
            override.max_tokens if override and override.max_tokens is not None else config.max_tokens
        )
        self.timeout_seconds = config.timeout_seconds
        self.governor = governor or LLMGovernor(config.max_concurrency, config.requests_per_minute)
        self.session_id = f"ses_automata_{uuid.uuid4().hex[:16]}"

    def _candidate_models(self) -> list[str]:
        seen: set[str] = set()
        models: list[str] = []
        for m in [self.primary_model, *self.fallback_models]:
            norm = _normalize_model_id(m, self.base_url)
            if norm and norm not in seen:
                seen.add(norm)
                models.append(norm)
        return models

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> LLMResponse:
        if not self.api_key:
            raise LLMError(
                "No LLM API key configured. Set AUTOMATA_LLM_API_KEY, OPENCODE_API_KEY, "
                "config.yaml llm.api_key, or authenticate OpenCode Go."
            )

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if "opencode.ai" in self.base_url:
            headers["x-opencode-session"] = self.session_id
            headers["x-opencode-request"] = f"req_{uuid.uuid4().hex[:16]}"
            headers["x-opencode-client"] = "tinyrooms-automata"

        last_error = "No models configured."
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            for model in self._candidate_models():
                model_messages = messages
                if "subq-savant" in model and _has_tool_history(messages):
                    # subq's upstream rejects replayed assistant tool-call history;
                    # flatten prior calls/results into a plain-text transcript.
                    model_messages = _flatten_tool_history(messages)
                body: dict[str, Any] = {
                    "model": model,
                    "messages": model_messages,
                    "temperature": self.temperature,
                    "max_tokens": self.max_tokens,
                }
                if tools:
                    body["tools"] = tools
                    body["tool_choice"] = tool_choice

                try:
                    async with self.governor.acquire():
                        resp = await client.post(url, headers=headers, json=body)
                except httpx.HTTPError as exc:
                    last_error = f"{model}: network error: {exc}"
                    continue

                if resp.status_code in (429, 500, 502, 503, 504, 404):
                    last_error = f"{model}: HTTP {resp.status_code}: {resp.text[:240]}"
                    continue
                if resp.status_code in (400, 422):
                    # Malformed/unsupported request for this candidate model (for
                    # example a model whose upstream cannot replay tool-call
                    # history). Try the next candidate instead of aborting.
                    last_error = f"{model}: HTTP {resp.status_code}: {resp.text[:240]}"
                    continue
                if resp.status_code >= 400:
                    raise LLMError(f"{model}: HTTP {resp.status_code}: {resp.text[:400]}")

                try:
                    data = resp.json()
                except ValueError as exc:
                    last_error = f"{model}: invalid JSON response: {exc}"
                    continue

                return self._parse_response(model, data)

        raise LLMError(f"All LLM models failed. Last error: {last_error}")

    @staticmethod
    def _parse_response(model: str, data: dict[str, Any]) -> LLMResponse:
        choices = data.get("choices") or []
        if not choices:
            return LLMResponse(model=model, content="", finish_reason="empty", usage=data.get("usage") or {})

        choice = choices[0]
        message = choice.get("message") or {}
        content = str(message.get("content") or "")
        finish_reason = str(choice.get("finish_reason") or "")

        tool_calls: list[ToolCall] = []
        raw_calls = message.get("tool_calls") or []
        for idx, tc in enumerate(raw_calls):
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            raw_args = fn.get("arguments") or "{}"
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args) if raw_args.strip() else {}
                except json.JSONDecodeError:
                    args = {"raw": raw_args}
            elif isinstance(raw_args, dict):
                args = raw_args
            else:
                args = {}
            if name:
                tool_calls.append(
                    ToolCall(
                        id=str(tc.get("id") or f"call_{idx}"),
                        name=name,
                        arguments=args if isinstance(args, dict) else {"value": args},
                    )
                )

        return LLMResponse(
            model=str(data.get("model") or model),
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=data.get("usage") if isinstance(data.get("usage"), dict) else {},
        )
