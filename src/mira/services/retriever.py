"""Hybrid retrieval: semantic vectors + keyword (ripgrep) with RRF fusion."""

from __future__ import annotations

from typing import Protocol

from mira.domain.models import CodeChunk, RetrievedChunk
from mira.storage.db import IndexDatabase, cosine_similarity_matrix
from mira.tools.grep import GrepTool
from mira.workspace import Workspace


class SupportsEmbed(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class Retriever:
    def __init__(
        self,
        workspace: Workspace,
        db: IndexDatabase,
        embedder: SupportsEmbed | None = None,
        *,
        max_chunks: int = 12,
    ) -> None:
        self.workspace = workspace
        self.db = db
        self.embedder = embedder
        self.max_chunks = max_chunks
        self._grep = GrepTool(workspace)

    async def retrieve(self, query: str) -> list[RetrievedChunk]:
        semantic = await self._semantic(query, k=self.max_chunks)
        keyword = self._keyword(query, k=self.max_chunks)
        if not semantic and not keyword:
            # Last resort: scan stored chunk text when grep found nothing
            keyword = self._keyword_from_chunks(query, k=self.max_chunks)
        return self._rrf_fuse(semantic, keyword, k=self.max_chunks)

    async def _semantic(self, query: str, k: int) -> list[RetrievedChunk]:
        if self.embedder is None:
            return []
        chunks = self.db.chunks_with_embeddings()
        if not chunks:
            return []
        vectors = [c.embedding for c in chunks if c.embedding]
        valid_chunks = [c for c in chunks if c.embedding]
        if not vectors:
            return []
        try:
            qvec = (await self.embedder.embed([query]))[0]
        except Exception:  # noqa: BLE001 — fall back to keyword-only
            return []
        scores = cosine_similarity_matrix(qvec, vectors)
        ranked = sorted(
            zip(valid_chunks, scores.tolist(), strict=True),
            key=lambda x: x[1],
            reverse=True,
        )[:k]
        return [
            RetrievedChunk(chunk=chunk, score=float(score), source="semantic")
            for chunk, score in ranked
        ]

    def _keyword(self, query: str, k: int) -> list[RetrievedChunk]:
        # Extract likely identifiers / terms
        terms = [t for t in query.replace("?", " ").split() if len(t) > 2][:5]
        if not terms:
            return []
        hits: dict[str, CodeChunk] = {}
        all_chunks = {(c.path, c.start_line, c.end_line): c for c in self.db.all_chunks()}
        if not all_chunks:
            return []
        for term in terms:
            result = self._grep.run(pattern=term, max_results=40)
            if not result.ok or not result.output or result.output == "(no matches)":
                continue
            for line in result.output.splitlines():
                parts = line.split(":", 2)
                if len(parts) < 2:
                    continue
                path, line_no_s = parts[0], parts[1]
                try:
                    line_no = int(line_no_s)
                except ValueError:
                    continue
                for (p, start, end), chunk in all_chunks.items():
                    if p == path and start <= line_no <= end:
                        hits[chunk.id] = chunk
                        break
                if len(hits) >= k:
                    break
            if len(hits) >= k:
                break
        return [
            RetrievedChunk(chunk=c, score=1.0 / (i + 1), source="keyword")
            for i, c in enumerate(hits.values())
        ]

    def _keyword_from_chunks(self, query: str, k: int) -> list[RetrievedChunk]:
        """Match query terms against stored chunk text (no embeddings required)."""
        terms = [t.lower() for t in query.replace("?", " ").split() if len(t) > 2][:5]
        if not terms:
            return []
        scored: list[tuple[float, CodeChunk]] = []
        for chunk in self.db.all_chunks():
            text = chunk.text.lower()
            hits = sum(1 for t in terms if t in text or t in chunk.symbol.lower())
            if hits:
                scored.append((float(hits), chunk))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            RetrievedChunk(chunk=c, score=score, source="keyword")
            for score, c in scored[:k]
        ]

    def _rrf_fuse(
        self,
        semantic: list[RetrievedChunk],
        keyword: list[RetrievedChunk],
        k: int,
        rrf_k: int = 60,
    ) -> list[RetrievedChunk]:
        scores: dict[str, float] = {}
        chunks: dict[str, CodeChunk] = {}
        for rank, item in enumerate(semantic):
            scores[item.chunk.id] = scores.get(item.chunk.id, 0.0) + 1.0 / (
                rrf_k + rank + 1
            )
            chunks[item.chunk.id] = item.chunk
        for rank, item in enumerate(keyword):
            scores[item.chunk.id] = scores.get(item.chunk.id, 0.0) + 1.0 / (
                rrf_k + rank + 1
            )
            chunks[item.chunk.id] = item.chunk
        ordered = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:k]
        return [
            RetrievedChunk(chunk=chunks[cid], score=score, source="rrf")
            for cid, score in ordered
        ]

    def repo_map(self, token_budget: int = 2000) -> str:
        entries = self.db.repo_map_entries(limit=300)
        lines: list[str] = []
        used = 0
        for path, symbol, start, end in entries:
            line = f"{path}:{start}-{end} {symbol}"
            cost = len(line.split())
            if used + cost > token_budget:
                break
            lines.append(line)
            used += cost
        return "\n".join(lines)
