"""mira init — configure provider and API key."""

from __future__ import annotations

import typer
from pydantic import SecretStr
from rich.console import Console
from rich.prompt import Prompt

from mira.config import MiraConfig, ProviderConfig, mira_home, save_config

console = Console()


def init_cmd(
    provider: str | None = typer.Option(
        None,
        "--provider",
        help="LLM provider: openai | anthropic | openrouter",
    ),
    model: str | None = typer.Option(None, "--model", help="Default chat model"),
    api_key: str | None = typer.Option(
        None,
        "--api-key",
        help="API key (or set via prompt / env)",
    ),
    embedding_model: str | None = typer.Option(
        None,
        "--embedding-model",
        help="Embedding model (OpenAI-compatible)",
    ),
) -> None:
    """Initialize Mira configuration under ~/.mira/."""
    mira_home().mkdir(parents=True, exist_ok=True)

    chosen_provider = provider or Prompt.ask(
        "Provider",
        choices=["openai", "anthropic", "openrouter"],
        default="openai",
    )
    default_models = {
        "openai": "gpt-4o-mini",
        "anthropic": "claude-sonnet-4-20250514",
        "openrouter": "openai/gpt-4o-mini",
    }
    chosen_model = model or Prompt.ask(
        "Chat model",
        default=default_models.get(chosen_provider, "gpt-4o-mini"),
    )
    chosen_embed = embedding_model or Prompt.ask(
        "Embedding model",
        default="text-embedding-3-small",
    )
    key = api_key
    if not key:
        key = Prompt.ask("API key", password=True)

    config = MiraConfig(
        provider=ProviderConfig(
            name=chosen_provider,  # type: ignore[arg-type]
            api_key=SecretStr(key) if key else None,
            model=chosen_model,
            embedding_model=chosen_embed,
        )
    )
    path = save_config(config)
    console.print(f"[green]Wrote config[/green] {path}")
    console.print("Next: run [bold]mira index[/bold] inside a git repository.")
