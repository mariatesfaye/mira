"""Indexer tests with fake embedder."""

from __future__ import annotations

from pathlib import Path

import pytest

from mira.services.indexer import Indexer, open_index_db
from mira.workspace import Workspace


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(t) % 7), 0.1, 0.2] for t in texts]


@pytest.mark.asyncio
async def test_index_sample_repo(sample_repo: Path, mira_home: Path) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    indexer = Indexer(ws, db, FakeEmbedder())
    stats = await indexer.index()
    assert stats.files_indexed >= 2
    assert db.count_chunks() >= 2
    # .env should not be indexed
    assert db.get_file_hash(".env") is None
    # incremental: second pass indexes 0
    stats2 = await indexer.index()
    assert stats2.files_indexed == 0
    db.close()
