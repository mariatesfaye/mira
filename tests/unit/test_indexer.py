"""Indexer tests — with and without embeddings."""

from __future__ import annotations

from pathlib import Path

import pytest

from mira.services.indexer import Indexer, open_index_db
from mira.workspace import Workspace


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(t) % 7), 0.1, 0.2] for t in texts]


class FailingEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("401 Unauthorized")


@pytest.mark.asyncio
async def test_index_sample_repo(sample_repo: Path, mira_home: Path) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    indexer = Indexer(ws, db, FakeEmbedder())
    stats = await indexer.index()
    assert stats.files_indexed >= 2
    assert db.count_chunks() >= 2
    assert stats.embeddings_written >= 2
    assert db.get_file_hash(".env") is None
    stats2 = await indexer.index()
    assert stats2.files_indexed == 0
    db.close()


@pytest.mark.asyncio
async def test_index_without_embedder(sample_repo: Path, mira_home: Path) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    stats = await Indexer(ws, db, embedder=None).index()
    assert stats.files_indexed >= 2
    assert db.count_chunks() >= 2
    assert stats.embeddings_skipped is True
    assert stats.embeddings_written == 0
    assert db.chunks_with_embeddings() == []
    assert len(db.chunks_without_embeddings()) == db.count_chunks()
    # incremental still works
    stats2 = await Indexer(ws, db, embedder=None).index()
    assert stats2.files_indexed == 0
    db.close()


@pytest.mark.asyncio
async def test_index_survives_embedding_401(sample_repo: Path, mira_home: Path) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    stats = await Indexer(ws, db, FailingEmbedder()).index()
    assert stats.chunks_upserted >= 2
    assert stats.embeddings_skipped is True
    assert db.count_chunks() >= 2
    assert db.chunks_with_embeddings() == []
    db.close()


@pytest.mark.asyncio
async def test_reindex_preserves_embeddings_for_unchanged(
    sample_repo: Path, mira_home: Path
) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    await Indexer(ws, db, FakeEmbedder()).index()
    before = {c.id: c.embedding for c in db.chunks_with_embeddings()}
    assert before
    # Second pass with failing embedder must not wipe existing vectors
    stats = await Indexer(ws, db, FailingEmbedder()).index()
    assert stats.files_indexed == 0
    after = {c.id: c.embedding for c in db.chunks_with_embeddings()}
    assert after == before
    db.close()


@pytest.mark.asyncio
async def test_backfill_embeddings_on_later_index(
    sample_repo: Path, mira_home: Path
) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    await Indexer(ws, db, embedder=None).index()
    assert db.chunks_with_embeddings() == []
    stats = await Indexer(ws, db, FakeEmbedder()).index()
    assert stats.files_indexed == 0  # content unchanged
    assert stats.embeddings_written >= 2
    assert len(db.chunks_with_embeddings()) >= 2
    db.close()
