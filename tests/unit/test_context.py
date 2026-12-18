"""Context assembler tests."""

from __future__ import annotations

from mira.domain.models import CodeChunk, RetrievedChunk
from mira.services.context import assemble_context, estimate_tokens


def test_estimate_tokens() -> None:
    assert estimate_tokens("abcd") == 1


def test_assemble_respects_budget() -> None:
    chunks = [
        RetrievedChunk(
            chunk=CodeChunk(
                id=str(i),
                path=f"f{i}.py",
                symbol="f",
                start_line=1,
                end_line=2,
                language="python",
                text="x" * 500,
                content_hash="h",
            ),
            score=1.0,
            source="semantic",
        )
        for i in range(20)
    ]
    text = assemble_context(
        repo_map="a.py:1 foo",
        chunks=chunks,
        question="q",
        token_budget=500,
        reserved_output=50,
    )
    assert "Retrieved code" in text
    assert estimate_tokens(text) < 600
