"""Retriever tests — keyword-only and semantic paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from mira.services.indexer import Indexer, open_index_db
from mira.services.retriever import Retriever
from mira.workspace import Workspace


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        # Distinct vectors by content length so ranking is deterministic enough
        return [[float(len(t) % 17), float(hash(t[:40]) % 50) / 50.0, 0.25] for t in texts]


@pytest.mark.asyncio
async def test_retrieve_without_embeddings_uses_keyword(
    sample_repo: Path, mira_home: Path
) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    await Indexer(ws, db, embedder=None).index()
    retriever = Retriever(ws, db, embedder=None)
    hits = await retriever.retrieve("How does hash_password work?")
    assert hits
    paths = {h.chunk.path for h in hits}
    assert any("auth" in p for p in paths)
    assert all(h.source in {"keyword", "rrf"} for h in hits)
    # No semantic source without embeddings
    assert all(h.chunk.embedding is None for h in hits)
    db.close()


@pytest.mark.asyncio
async def test_retrieve_with_embeddings_uses_semantic(
    sample_repo: Path, mira_home: Path
) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    await Indexer(ws, db, FakeEmbedder()).index()
    assert db.chunks_with_embeddings()
    retriever = Retriever(ws, db, FakeEmbedder())
    hits = await retriever.retrieve("password hashing verify")
    assert hits
    # Hybrid RRF; at least some chunks come from the index
    assert any(h.chunk.path.endswith("auth.py") for h in hits)
    db.close()


@pytest.mark.asyncio
async def test_semantic_degrades_when_query_embed_fails(
    sample_repo: Path, mira_home: Path
) -> None:
    ws = Workspace.discover(sample_repo)
    db = open_index_db(ws)
    await Indexer(ws, db, FakeEmbedder()).index()

    class Boom:
        async def embed(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("401")

    retriever = Retriever(ws, db, Boom())
    hits = await retriever.retrieve("hash_password")
    # Falls back to keyword via grep / chunk text
    assert hits
    db.close()
