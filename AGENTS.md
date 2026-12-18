# Mira — agent / contributor notes

## Principles

- Keep the **core** (`services/`, `tools/`, `providers/`, `domain/`) free of Typer/Rich UI concerns.
- Prefer small protocols over frameworks.
- Never add write/exec tools without going through `ApprovalGate`.
- Do not index or read secret paths (see `workspace.SECRET_*`).

## Commands that must stay read-only

`index`, `ask`, `review`, `config` (show) — no file mutation of the target repo.

## Adding an LLM provider

1. Implement `complete` / `stream` (and embeddings if applicable) in `providers/`.
2. Register in `providers/registry.py` `create_providers`.
3. Add a unit test with mocked HTTP (`respx`) if practical.

## Testing

- Unit tests with fixture repos under `tests/conftest.py`.
- Mark live API tests with `@pytest.mark.integration` (none required for CI).
- Run `uv run pytest` before merging.

## Style

- Python 3.12+, type hints, ruff-formatted.
- Prompts live in `src/mira/prompts/` — do not hardcode long prompts in the orchestrator.
