# Mira architecture

## Overview

Mira is a local-first CLI over a reusable Python core. The CLI is a thin adapter; indexing, retrieval, orchestration, and providers live in importable modules so a future web UI can call the same APIs.

```
CLI (Typer) → Orchestrator → Retriever / Tools / LLM providers
                    ↓
              IndexDatabase (SQLite under ~/.mira/cache/<hash>/)
```

## Layers

| Layer | Role |
|-------|------|
| `domain` | Dataclasses only |
| `tools` | Sandboxed repo I/O |
| `storage` | SQLite chunks + sessions |
| `providers` | Chat + embeddings |
| `services` | Index, retrieve, pack context, orchestrate, approve |
| `cli` | User-facing commands |

## Indexing

1. `git ls-files` for the tracked set.
2. Skip secrets, binaries, oversized files.
3. Chunk with tree-sitter (Python / JS / TS) or line windows.
4. Embed via the configured embedding provider.
5. Upsert by content hash (incremental).

## Ask

1. Embed the question; cosine-rank stored vectors.
2. Keyword search via ripgrep; map hits to chunks.
3. Fuse with Reciprocal Rank Fusion.
4. Pack repo map + chunks into a token budget.
5. Stream the LLM answer (citations expected as `path:start-end`).

## Review

1. Collect `git diff` (working / staged / range).
2. Attach truncated file context for changed paths.
3. Ask the model for a summary + JSON findings.

## Writes (post-MVP path)

`improve` and `testgen` produce content, show a diff or preview, then call `ApprovalGate` before `write_file_safely`.

## Config

`~/.mira/config.toml` plus env overrides: `MIRA_HOME`, `MIRA_API_KEY`, `MIRA_PROVIDER`, `MIRA_MODEL`.
