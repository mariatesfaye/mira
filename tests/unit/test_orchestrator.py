"""Orchestrator tests with fake LLM."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from mira.config import MiraConfig
from mira.domain.models import Completion, CompletionUsage, Message, StreamEvent, ToolSpec
from mira.services.approval import AlwaysAllowGate, AlwaysDenyGate
from mira.services.indexer import Indexer, open_index_db
from mira.services.orchestrator import Orchestrator, _parse_findings
from mira.services.patch_validate import PatchValidationError
from mira.workspace import Workspace


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]


class FakeLLM:
    def __init__(self, content: str) -> None:
        self.content = content
        self.model = "fake"

    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> Completion:
        return Completion(
            content=self.content,
            model=self.model,
            usage=CompletionUsage(),
        )

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="text", text=self.content)
        yield StreamEvent(type="done")


def test_parse_findings() -> None:
    text = """
Summary here.

```json
[
  {
    "severity": "high",
    "title": "Bug",
    "description": "oops",
    "path": "a.py",
    "start_line": 1,
    "end_line": 2,
    "suggestion": "fix"
  }
]
```
"""
    findings = _parse_findings(text)
    assert len(findings) == 1
    assert findings[0].title == "Bug"


@pytest.mark.asyncio
async def test_ask_with_fake_llm(sample_repo: Path, mira_home: Path) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    await Indexer(ws, db, FakeEmbedder()).index()
    orch = Orchestrator(
        ws,
        MiraConfig(),
        FakeLLM("Auth lives in src/auth.py:1-20"),
        FakeEmbedder(),
        db,
    )
    answer = await orch.ask("How does auth work?")
    assert "auth" in answer.lower()
    db.close()


@pytest.mark.asyncio
async def test_review_empty_diff(sample_repo: Path, mira_home: Path) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    orch = Orchestrator(ws, MiraConfig(), FakeLLM("x"), FakeEmbedder(), db)
    result = await orch.review()
    assert result.findings == []
    assert "No changes" in result.summary
    db.close()


@pytest.mark.asyncio
async def test_apply_requires_approval(sample_repo: Path, mira_home: Path) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    good = "```python\ndef add(a, b):\n    return a + b\n```"
    orch = Orchestrator(
        ws,
        MiraConfig(),
        FakeLLM(good),
        FakeEmbedder(),
        db,
        approval=AlwaysDenyGate(),
    )
    proposal = await orch.propose_patch("noop", "src/util.py")
    assert proposal.valid
    assert not orch.apply_patch(proposal)

    orch.approval = AlwaysAllowGate()
    assert orch.apply_patch(proposal)
    db.close()


@pytest.mark.asyncio
async def test_apply_rejects_invalid_proposal(sample_repo: Path, mira_home: Path) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    orch = Orchestrator(
        ws,
        MiraConfig(),
        FakeLLM("Sure, done."),
        FakeEmbedder(),
        db,
        approval=AlwaysAllowGate(),
    )
    proposal = await orch.propose_patch("noop", "src/util.py")
    assert not proposal.valid
    with pytest.raises(PatchValidationError):
        orch.apply_patch(proposal)
    db.close()
