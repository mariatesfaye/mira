"""Provider HTTP contract tests with respx."""

from __future__ import annotations

import httpx
import pytest
import respx

from mira.domain.models import Message, Role
from mira.providers.openai_compat import OpenAICompatibleProvider


@pytest.mark.asyncio
@respx.mock
async def test_openai_complete() -> None:
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "gpt-4o-mini",
                "choices": [
                    {"message": {"role": "assistant", "content": "hello"}, "index": 0}
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )
    )
    provider = OpenAICompatibleProvider(api_key="sk-test", model="gpt-4o-mini")
    result = await provider.complete([Message(role=Role.USER, content="hi")])
    assert result.content == "hello"
    await provider.aclose()


@pytest.mark.asyncio
@respx.mock
async def test_openai_embed() -> None:
    respx.post("https://api.openai.com/v1/embeddings").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [{"embedding": [0.1, 0.2], "index": 0}],
            },
        )
    )
    provider = OpenAICompatibleProvider(api_key="sk-test", model="gpt-4o-mini")
    vectors = await provider.embed(["abc"])
    assert vectors == [[0.1, 0.2]]
    await provider.aclose()
