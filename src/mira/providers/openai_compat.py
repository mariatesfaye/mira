"""OpenAI-compatible chat + embeddings (OpenAI, OpenRouter, etc.)."""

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


class OpenAICompatibleProvider:
    name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str = "https://api.openai.com/v1",
        embedding_model: str = "text-embedding-3-small",
        timeout: float = 120.0,
        provider_name: str = "openai",
    ) -> None:
        self.name = provider_name
        self.api_key = api_key
        self.model = model
        self.embedding_model = embedding_model
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            timeout=timeout,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _messages_payload(self, messages: list[Message]) -> list[dict[str, Any]]:
        payload: list[dict[str, Any]] = []
        for msg in messages:
            item: dict[str, Any] = {"role": msg.role.value, "content": msg.content}
            if msg.name:
                item["name"] = msg.name
            if msg.tool_call_id:
                item["tool_call_id"] = msg.tool_call_id
            payload.append(item)
        return payload

    def _tools_payload(self, tools: list[ToolSpec] | None) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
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
        body: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages_payload(messages),
            "temperature": temperature,
        }
        tools_payload = self._tools_payload(tools)
        if tools_payload:
            body["tools"] = tools_payload
        resp = await self._client.post("/chat/completions", json=body)
        resp.raise_for_status()
        data = resp.json()
        choice = data["choices"][0]
        message = choice["message"]
        tool_calls: list[ToolCall] = []
        for tc in message.get("tool_calls") or []:
            args_raw = tc["function"].get("arguments") or "{}"
            try:
                args = json.loads(args_raw)
            except json.JSONDecodeError:
                args = {"raw": args_raw}
            tool_calls.append(
                ToolCall(
                    id=tc.get("id", ""),
                    name=tc["function"]["name"],
                    arguments=args if isinstance(args, dict) else {"raw": args_raw},
                )
            )
        usage_raw = data.get("usage") or {}
        return Completion(
            content=message.get("content") or "",
            tool_calls=tool_calls,
            model=data.get("model", self.model),
            usage=CompletionUsage(
                prompt_tokens=int(usage_raw.get("prompt_tokens") or 0),
                completion_tokens=int(usage_raw.get("completion_tokens") or 0),
                total_tokens=int(usage_raw.get("total_tokens") or 0),
            ),
        )

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[StreamEvent]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages_payload(messages),
            "temperature": temperature,
            "stream": True,
        }
        tools_payload = self._tools_payload(tools)
        if tools_payload:
            body["tools"] = tools_payload

        async with self._client.stream("POST", "/chat/completions", json=body) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                payload = line[6:].strip()
                if payload == "[DONE]":
                    yield StreamEvent(type="done")
                    return
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                delta = data["choices"][0].get("delta") or {}
                text = delta.get("content")
                if text:
                    yield StreamEvent(type="text", text=text)
        yield StreamEvent(type="done")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        # Batch in chunks of 64
        out: list[list[float]] = []
        batch_size = 64
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = await self._client.post(
                "/embeddings",
                json={"model": self.embedding_model, "input": batch},
            )
            resp.raise_for_status()
            data = resp.json()
            items = sorted(data["data"], key=lambda x: x["index"])
            out.extend([list(map(float, item["embedding"])) for item in items])
        return out


def messages_from_role_content(pairs: list[tuple[Role, str]]) -> list[Message]:
    return [Message(role=role, content=content) for role, content in pairs]
