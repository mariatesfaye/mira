"""Index database tests."""

from __future__ import annotations

from pathlib import Path

from mira.domain.models import CodeChunk, Role
from mira.storage.db import IndexDatabase, cosine_similarity_matrix


def test_upsert_and_query(tmp_path: Path) -> None:
    db = IndexDatabase(tmp_path / "index.sqlite3")
    chunk = CodeChunk(
        id="abc",
        path="a.py",
        symbol="foo",
        start_line=1,
        end_line=3,
        language="python",
        text="def foo():\n    return 1\n",
        content_hash="h1",
        embedding=[0.1, 0.2, 0.3],
    )
    db.upsert_file("a.py", "h1", "python", 1.0, [chunk])
    assert db.count_files() == 1
    assert db.count_chunks() == 1
    assert db.get_file_hash("a.py") == "h1"
    chunks = db.chunks_with_embeddings()
    assert len(chunks) == 1
    assert chunks[0].embedding is not None

    db.prune_missing(set())
    assert db.count_files() == 0
    db.close()


def test_sessions(tmp_path: Path) -> None:
    db = IndexDatabase(tmp_path / "index.sqlite3")
    session = db.create_session("s1", "/tmp/repo")
    assert session.id == "s1"
    db.append_turn("s1", Role.USER, "hello")
    db.append_turn("s1", Role.ASSISTANT, "hi")
    loaded = db.load_session("s1")
    assert loaded is not None
    assert len(loaded.turns) == 2
    db.close()


def test_cosine() -> None:
    scores = cosine_similarity_matrix([1.0, 0.0], [[1.0, 0.0], [0.0, 1.0]])
    assert scores[0] > scores[1]
