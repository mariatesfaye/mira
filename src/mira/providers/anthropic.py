"""Anthropic Messages API provider."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from mira.domain.models import (
    Completion,
    CompletionUsage,
    Message,
    Role,
    StreamEvent,
    ToolCall,
    ToolSpec,
)


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str = "https://api.anthropic.com",
        timeout: float = 120.0,
        # Anthropic has no native embeddings; callers should use a separate embedder.
        embedding_model: str = "text-embedding-3-small",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.embedding_model = embedding_model
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            timeout=timeout,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _split_messages(
        self, messages: list[Message]
    ) -> tuple[str | None, list[dict[str, Any]]]:
        system_parts: list[str] = []
        converted: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == Role.SYSTEM:
                system_parts.append(msg.content)
                continue
            role = "assistant" if msg.role == Role.ASSISTANT else "user"
            if msg.role == Role.TOOL:
                converted.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": msg.tool_call_id or "",
                                "content": msg.content,
                            }
                        ],
                    }
                )
            else:
                converted.append({"role": role, "content": msg.content})
        system = "\n\n".join(system_parts) if system_parts else None
        return system, converted

    def _tools_payload(self, tools: list[ToolSpec] | None) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.parameters,
            }
            for t in tools
        ]

    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> Completion:
        system, converted = self._split_messages(messages)
        body: dict[str, Any] = {
            "model": self.model,
            "messages": converted,
            "max_tokens": 4096,
            "temperature": temperature,
        }
        if system:
            body["system"] = system
        tools_payload = self._tools_payload(tools)
        if tools_payload:
            body["tools"] = tools_payload

        resp = await self._client.post("/v1/messages", json=body)
        resp.raise_for_status()
        data = resp.json()
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(block.get("text") or "")
            elif block.get("type") == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block.get("id", ""),
                        name=block.get("name", ""),
                        arguments=block.get("input") or {},
                    )
                )
        usage_raw = data.get("usage") or {}
        return Completion(
            content="".join(text_parts),
            tool_calls=tool_calls,
            model=data.get("model", self.model),
            usage=CompletionUsage(
                prompt_tokens=int(usage_raw.get("input_tokens") or 0),
                completion_tokens=int(usage_raw.get("output_tokens") or 0),
                total_tokens=int(usage_raw.get("input_tokens") or 0)
                + int(usage_raw.get("output_tokens") or 0),
            ),
        )

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[StreamEvent]:
        system, converted = self._split_messages(messages)
        body: dict[str, Any] = {
            "model": self.model,
            "messages": converted,
            "max_tokens": 4096,
            "temperature": temperature,
            "stream": True,
        }
        if system:
            body["system"] = system
        tools_payload = self._tools_payload(tools)
        if tools_payload:
            body["tools"] = tools_payload

        async with self._client.stream("POST", "/v1/messages", json=body) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                payload = line[6:].strip()
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                etype = data.get("type")
                if etype == "content_block_delta":
                    delta = data.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        yield StreamEvent(type="text", text=delta.get("text") or "")
                elif etype == "message_stop":
                    yield StreamEvent(type="done")
                    return
        yield StreamEvent(type="done")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError(
            "Anthropic does not provide embeddings. "
            "Configure an OpenAI-compatible embedding provider or use openai/openrouter."
        )
