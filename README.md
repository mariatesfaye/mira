# Mira

**Mira** is a local-first AI engineering companion. It indexes a Git repository, answers questions about the code, reviews diffs, and (with explicit approval) can propose patches or generate tests.

## Features (MVP+)

- `mira index` — AST-aware chunking (tree-sitter) + embeddings, incremental
- `mira ask` — hybrid retrieval (semantic + ripgrep) with citations
- `mira review` — review unstaged / staged / ranged diffs
- `mira improve` / `mira testgen` — propose writes; apply only after approval
- Pluggable providers: OpenAI, Anthropic, OpenRouter
- Core library independent of the CLI (future web UI can reuse it)

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (recommended)
- `git`
- `rg` (ripgrep) recommended for fast search; a Python fallback exists
- An API key for your chosen provider

## Install

```bash
cd Mira
uv sync
uv run mira --help
```

## Quick start

```bash
# Configure provider + API key (~/.mira/config.toml)
uv run mira init

# Or set env vars
export MIRA_API_KEY=sk-...
export MIRA_PROVIDER=openai   # openai | anthropic | openrouter
export MIRA_MODEL=gpt-4o-mini

# Inside a git repo
uv run mira index
uv run mira ask "How does authentication work?"
uv run mira review --staged
```

## Commands

| Command | Description |
|---------|-------------|
| `mira init` | Write `~/.mira/config.toml` |
| `mira config` | Show or set config keys |
| `mira index` | Build/refresh the repo index |
| `mira ask "..."` | Ask a question (optional `--session ID`) |
| `mira review` | Review working tree diff |
| `mira review --staged` | Review staged diff |
| `mira review --base main...HEAD` | Review a range |
| `mira improve PATH -i "..."` | Propose a file change (`--dry-run` / `--yes`) |
| `mira testgen PATH` | Generate tests (`--dry-run` / `--yes`) |

## Safety

- Read-only by default for ask/review/index.
- Secret paths (`.env`, `*.pem`, keys) are never indexed or read via tools.
- All paths are sandboxed to the git workspace root.
- `improve` / `testgen` require interactive approval unless `--yes`.

## Development

```bash
uv sync
uv run pytest
uv run ruff check src tests
uv run mypy src/mira
```

## Layout

```
src/mira/
  domain/       # pure models
  providers/    # LLM adapters
  tools/        # read/grep/git (+ gated write)
  services/     # index, retrieve, orchestrate, approval
  storage/      # SQLite
  cli/          # Typer adapter
  prompts/      # markdown templates
```

See [docs/architecture.md](docs/architecture.md) for design details.
