"""Provider factory registry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mira.config import MiraConfig, resolve_api_key
from mira.providers.anthropic import AnthropicProvider
from mira.providers.openai_compat import OpenAICompatibleProvider


@dataclass
class ProviderBundle:
    llm: Any
    embedder: Any

    async def aclose(self) -> None:
        if hasattr(self.llm, "aclose"):
            await self.llm.aclose()
        if self.embedder is not self.llm and hasattr(self.embedder, "aclose"):
            await self.embedder.aclose()


def create_providers(config: MiraConfig) -> ProviderBundle:
    api_key = resolve_api_key(config)
    name = config.provider.name
    model = config.provider.model
    embedding_model = config.provider.embedding_model
    base_url = config.provider.base_url

    if name == "anthropic":
        llm = AnthropicProvider(
            api_key=api_key,
            model=model,
            base_url=base_url or "https://api.anthropic.com",
        )
        # Prefer OPENAI_API_KEY for embeddings when using Anthropic chat.
        import os

        embed_key = os.environ.get("OPENAI_API_KEY") or api_key
        embed_base = (
            os.environ.get("MIRA_EMBEDDING_BASE_URL") or "https://api.openai.com/v1"
        )
        embedder = OpenAICompatibleProvider(
            api_key=embed_key,
            model=model,
            base_url=embed_base,
            embedding_model=embedding_model,
            provider_name="openai-embeddings",
        )
        return ProviderBundle(llm=llm, embedder=embedder)

    if name == "openrouter":
        openrouter = OpenAICompatibleProvider(
            api_key=api_key,
            model=model,
            base_url=base_url or "https://openrouter.ai/api/v1",
            embedding_model=embedding_model,
            provider_name="openrouter",
        )
        return ProviderBundle(llm=openrouter, embedder=openrouter)

    openai = OpenAICompatibleProvider(
        api_key=api_key,
        model=model,
        base_url=base_url or "https://api.openai.com/v1",
        embedding_model=embedding_model,
        provider_name="openai",
    )
    return ProviderBundle(llm=openai, embedder=openai)
