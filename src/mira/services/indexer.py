"""Repository indexing service."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Protocol

from mira.domain.models import CodeChunk, IndexStats
from mira.services.chunker import chunk_source, content_hash, detect_language
from mira.storage.db import IndexDatabase
from mira.tools.git import list_tracked_files
from mira.workspace import PathEscapeError, Workspace

ProgressCallback = Callable[[str], None]


class SupportsEmbed(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


SKIP_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".bz2",
    ".xz",
    ".7z",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp3",
    ".mp4",
    ".mov",
    ".wasm",
    ".so",
    ".dylib",
    ".dll",
    ".exe",
    ".bin",
    ".lock",
}

SKIP_NAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "uv.lock",
    "Cargo.lock",
}


class Indexer:
    def __init__(
        self,
        workspace: Workspace,
        db: IndexDatabase,
        embedder: SupportsEmbed | None = None,
        *,
        max_file_bytes: int = 512_000,
    ) -> None:
        self.workspace = workspace
        self.db = db
        self.embedder = embedder
        self.max_file_bytes = max_file_bytes

    async def index(self, progress: ProgressCallback | None = None) -> IndexStats:
        started = time.perf_counter()
        files = list_tracked_files(self.workspace)
        keep: set[str] = set()
        files_seen = 0
        files_indexed = 0
        files_skipped = 0
        chunks_upserted = 0
        embeddings_written = 0
        embeddings_skipped = False
        pending_meta: list[tuple[str, str, str, float, list[CodeChunk]]] = []

        for rel in files:
            files_seen += 1
            # Always resolve through the sandbox — rejects outbound symlinks.
            try:
                path = self.workspace.resolve_path(rel)
            except PathEscapeError:
                files_skipped += 1
                if progress:
                    progress(f"skipped escape/symlink: {rel}")
                continue

            if self.workspace.is_denied(path) or self.workspace.is_denied_repo_path(rel):
                files_skipped += 1
                continue
            if path.name in SKIP_NAMES or path.suffix.lower() in SKIP_SUFFIXES:
                files_skipped += 1
                continue
            if not path.is_file():
                files_skipped += 1
                continue
            try:
                size = path.stat().st_size
            except OSError:
                files_skipped += 1
                continue
            if size > self.max_file_bytes or size == 0:
                files_skipped += 1
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="strict")
            except (OSError, UnicodeDecodeError):
                files_skipped += 1
                continue

            digest = content_hash(text)
            keep.add(rel)
            existing = self.db.get_file_hash(rel)
            if existing == digest:
                # Unchanged: keep existing rows (and any valid embeddings).
                continue

            language = detect_language(path)
            chunks = chunk_source(rel, text, language)
            pending_meta.append((rel, digest, language, path.stat().st_mtime, chunks))
            files_indexed += 1
            if progress:
                progress(f"queued {rel} ({len(chunks)} chunks)")

        # Persist changed files first (chunks may lack embeddings).
        for rel, digest, language, mtime, chunks in pending_meta:
            self.db.upsert_file(rel, digest, language, mtime, chunks)
            chunks_upserted += len(chunks)

        # Optional embeddings for newly upserted chunks + any prior NULL vectors.
        if self.embedder is not None:
            written, skipped = await self._embed_missing(progress=progress)
            embeddings_written = written
            embeddings_skipped = skipped
        else:
            embeddings_skipped = True
            if progress and chunks_upserted:
                progress("stored chunks without embeddings (no embedder configured)")

        removed = self.db.prune_missing(keep)
        self.db.set_meta("workspace_root", str(self.workspace.root))
        self.db.set_meta("last_indexed_at", str(time.time()))
        duration = time.perf_counter() - started
        if progress and removed:
            progress(f"pruned {removed} deleted files")
        return IndexStats(
            files_seen=files_seen,
            files_indexed=files_indexed,
            files_skipped=files_skipped,
            chunks_upserted=chunks_upserted,
            duration_seconds=duration,
            embeddings_written=embeddings_written,
            embeddings_skipped=embeddings_skipped,
        )

    async def _embed_missing(
        self,
        *,
        progress: ProgressCallback | None,
    ) -> tuple[int, bool]:
        """Embed chunks that lack vectors. Returns (written, skipped_due_to_error)."""
        assert self.embedder is not None
        missing = self.db.chunks_without_embeddings()
        if not missing:
            return 0, False
        if progress:
            progress(f"embedding {len(missing)} chunks…")
        texts = [c.text[:6000] for c in missing]
        try:
            vectors = await self.embedder.embed(texts)
        except Exception as exc:  # noqa: BLE001 — degrade to keyword-only index
            if progress:
                progress(f"embedding unavailable ({exc}); chunks kept without vectors")
            return 0, True
        if len(vectors) != len(missing):
            if progress:
                progress("embedding response size mismatch; chunks kept without vectors")
            return 0, True
        written = 0
        for chunk, vec in zip(missing, vectors, strict=True):
            self.db.update_chunk_embedding(chunk.id, vec)
            written += 1
        return written, False


def open_index_db(workspace: Workspace) -> IndexDatabase:
    from mira.config import cache_dir_for

    cache = cache_dir_for(workspace.root)
    return IndexDatabase(cache / "index.sqlite3")
