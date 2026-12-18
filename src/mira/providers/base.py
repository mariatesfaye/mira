"""LLM and embedding provider protocols."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

from mira.domain.models import Completion, Message, StreamEvent, ToolSpec


class LLMProvider(Protocol):
    name: str

    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> Completion: ...

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[StreamEvent]: ...


class EmbeddingProvider(Protocol):
    name: str

    async def embed(self, texts: list[str]) -> list[list[float]]: ...
