"""mira config — show or update configuration."""

from __future__ import annotations

import typer
from rich.console import Console

from mira.config import config_path, load_config, save_config

console = Console()


def config_cmd(
    key: str | None = typer.Argument(
        None,
        help="Optional dotted key to set, e.g. provider.model",
    ),
    value: str | None = typer.Argument(
        None,
        help="Value to set when key is provided",
    ),
    show: bool = typer.Option(True, "--show/--no-show", help="Show current config"),
) -> None:
    """Show or update Mira configuration."""
    config = load_config()

    if key is not None:
        if value is None:
            console.print("[red]Provide a value when setting a key.[/red]")
            raise typer.Exit(1)
        _set_key(config, key, value)
        path = save_config(config)
        console.print(f"[green]Updated[/green] {key} → saved {path}")
        return

    if show:
        provider = config.provider
        key_set = provider.api_key is not None and bool(provider.api_key.get_secret_value())
        console.print(f"Config file: {config_path()}")
        console.print(f"provider.name           = {provider.name}")
        console.print(f"provider.model          = {provider.model}")
        console.print(f"provider.embedding_model= {provider.embedding_model}")
        console.print(f"provider.base_url       = {provider.base_url or '(default)'}")
        console.print(f"provider.api_key        = {'***' if key_set else '(not set)'}")
        console.print(f"max_file_bytes          = {config.max_file_bytes}")
        console.print(f"max_chunks_per_query    = {config.max_chunks_per_query}")
        console.print(f"context_token_budget    = {config.context_token_budget}")


def _set_key(config: object, key: str, value: str) -> None:
    from mira.config import MiraConfig

    assert isinstance(config, MiraConfig)
    mapping = {
        "provider.name": ("provider", "name"),
        "provider.model": ("provider", "model"),
        "provider.embedding_model": ("provider", "embedding_model"),
        "provider.base_url": ("provider", "base_url"),
        "provider.api_key": ("provider", "api_key"),
        "max_file_bytes": ("max_file_bytes",),
        "max_chunks_per_query": ("max_chunks_per_query",),
        "context_token_budget": ("context_token_budget",),
        "repo_map_token_budget": ("repo_map_token_budget",),
    }
    if key not in mapping:
        raise typer.BadParameter(f"Unknown key: {key}")
    path = mapping[key]
    if len(path) == 1:
        field = path[0]
        current = getattr(config, field)
        if isinstance(current, int):
            setattr(config, field, int(value))
        else:
            setattr(config, field, value)
    else:
        parent = getattr(config, path[0])
        field = path[1]
        if field == "api_key":
            from pydantic import SecretStr

            setattr(parent, field, SecretStr(value))
        else:
            setattr(parent, field, value)
