"""SQLite storage for index chunks, embeddings, and sessions."""

from __future__ import annotations

import json
import sqlite3
import struct
import time
from pathlib import Path
from typing import Any

import numpy as np

from mira.domain.models import ChatSession, CodeChunk, Role, SessionTurn

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    language TEXT NOT NULL,
    mtime REAL NOT NULL,
    indexed_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    symbol TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    language TEXT NOT NULL,
    text TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    embedding BLOB,
    FOREIGN KEY (path) REFERENCES files(path) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_chunks_path ON chunks(path);
CREATE INDEX IF NOT EXISTS idx_chunks_symbol ON chunks(symbol);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    workspace_root TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS session_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_session_turns_session ON session_turns(session_id);
"""


def pack_embedding(values: list[float]) -> bytes:
    arr = np.asarray(values, dtype=np.float32)
    return arr.tobytes()


def unpack_embedding(blob: bytes | None) -> list[float] | None:
    if blob is None:
        return None
    arr = np.frombuffer(blob, dtype=np.float32)
    return arr.tolist()


class IndexDatabase:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def _init_schema(self) -> None:
        if SCHEMA_PATH.exists():
            schema = SCHEMA_PATH.read_text(encoding="utf-8")
        else:
            schema = SCHEMA_SQL
        self._conn.executescript(schema)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> IndexDatabase:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def get_file_hash(self, path: str) -> str | None:
        row = self._conn.execute(
            "SELECT content_hash FROM files WHERE path = ?", (path,)
        ).fetchone()
        return None if row is None else str(row["content_hash"])

    def delete_file(self, path: str) -> None:
        self._conn.execute("DELETE FROM chunks WHERE path = ?", (path,))
        self._conn.execute("DELETE FROM files WHERE path = ?", (path,))

    def upsert_file(
        self,
        path: str,
        content_hash: str,
        language: str,
        mtime: float,
        chunks: list[CodeChunk],
    ) -> None:
        now = time.time()
        self.delete_file(path)
        self._conn.execute(
            """
            INSERT INTO files(path, content_hash, language, mtime, indexed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (path, content_hash, language, mtime, now),
        )
        for chunk in chunks:
            emb = pack_embedding(chunk.embedding) if chunk.embedding else None
            self._conn.execute(
                """
                INSERT INTO chunks(
                    id, path, symbol, start_line, end_line, language, text, content_hash, embedding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.id,
                    chunk.path,
                    chunk.symbol,
                    chunk.start_line,
                    chunk.end_line,
                    chunk.language,
                    chunk.text,
                    chunk.content_hash,
                    emb,
                ),
            )
        self._conn.commit()

    def prune_missing(self, keep_paths: set[str]) -> int:
        rows = self._conn.execute("SELECT path FROM files").fetchall()
        removed = 0
        for row in rows:
            path = str(row["path"])
            if path not in keep_paths:
                self.delete_file(path)
                removed += 1
        if removed:
            self._conn.commit()
        return removed

    def all_chunks(self) -> list[CodeChunk]:
        rows = self._conn.execute("SELECT * FROM chunks").fetchall()
        return [self._row_to_chunk(row) for row in rows]

    def chunks_with_embeddings(self) -> list[CodeChunk]:
        rows = self._conn.execute(
            "SELECT * FROM chunks WHERE embedding IS NOT NULL"
        ).fetchall()
        return [self._row_to_chunk(row) for row in rows]

    def chunks_without_embeddings(self) -> list[CodeChunk]:
        rows = self._conn.execute(
            "SELECT * FROM chunks WHERE embedding IS NULL"
        ).fetchall()
        return [self._row_to_chunk(row) for row in rows]

    def update_chunk_embedding(self, chunk_id: str, embedding: list[float]) -> None:
        self._conn.execute(
            "UPDATE chunks SET embedding = ? WHERE id = ?",
            (pack_embedding(embedding), chunk_id),
        )
        self._conn.commit()

    def repo_map_entries(self, limit: int = 200) -> list[tuple[str, str, int, int]]:
        rows = self._conn.execute(
            """
            SELECT path, symbol, start_line, end_line
            FROM chunks
            WHERE symbol != '' AND symbol != '<module>'
            ORDER BY path, start_line
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            (
                str(r["path"]),
                str(r["symbol"]),
                int(r["start_line"]),
                int(r["end_line"]),
            )
            for r in rows
        ]

    def count_chunks(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()
        return int(row["n"]) if row else 0

    def count_files(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS n FROM files").fetchone()
        return int(row["n"]) if row else 0

    def set_meta(self, key: str, value: str) -> None:
        self._conn.execute(
            """
            INSERT INTO meta(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        self._conn.commit()

    def get_meta(self, key: str) -> str | None:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return None if row is None else str(row["value"])

    def create_session(self, session_id: str, workspace_root: str) -> ChatSession:
        now = time.time()
        self._conn.execute(
            "INSERT INTO sessions(id, workspace_root, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (session_id, workspace_root, now, now),
        )
        self._conn.commit()
        return ChatSession(id=session_id, workspace_root=workspace_root, turns=[])

    def append_turn(self, session_id: str, role: Role, content: str) -> None:
        now = time.time()
        self._conn.execute(
            "INSERT INTO session_turns(session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (session_id, role.value, content, now),
        )
        self._conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE id = ?",
            (now, session_id),
        )
        self._conn.commit()

    def load_session(self, session_id: str) -> ChatSession | None:
        row = self._conn.execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return None
        turns_rows = self._conn.execute(
            "SELECT role, content FROM session_turns WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()
        turns = [
            SessionTurn(role=Role(str(t["role"])), content=str(t["content"])) for t in turns_rows
        ]
        return ChatSession(
            id=session_id,
            workspace_root=str(row["workspace_root"]),
            turns=turns,
        )

    def _row_to_chunk(self, row: sqlite3.Row) -> CodeChunk:
        return CodeChunk(
            id=str(row["id"]),
            path=str(row["path"]),
            symbol=str(row["symbol"]),
            start_line=int(row["start_line"]),
            end_line=int(row["end_line"]),
            language=str(row["language"]),
            text=str(row["text"]),
            content_hash=str(row["content_hash"]),
            embedding=unpack_embedding(row["embedding"]),
        )


def cosine_similarity_matrix(
    query: list[float],
    corpus: list[list[float]],
) -> np.ndarray[Any, np.dtype[np.floating[Any]]]:
    if not corpus:
        return np.asarray([], dtype=np.float32)
    q = np.asarray(query, dtype=np.float32)
    m = np.asarray(corpus, dtype=np.float32)
    q_norm = np.linalg.norm(q) + 1e-9
    m_norm = np.linalg.norm(m, axis=1) + 1e-9
    result = (m @ q) / (m_norm * q_norm)
    return np.asarray(result, dtype=np.float32)


def dump_json(value: object) -> str:
    return json.dumps(value)


# silence unused import warning for struct if kept for future
_ = struct
