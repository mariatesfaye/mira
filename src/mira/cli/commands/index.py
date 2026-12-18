"""mira index — build or refresh the repository index."""

from __future__ import annotations

import asyncio

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from mira.config import load_config
from mira.providers.registry import create_providers
from mira.services.indexer import Indexer, open_index_db
from mira.workspace import Workspace, WorkspaceError

console = Console()


def index_cmd(
    path: str | None = typer.Option(
        None,
        "--path",
        help="Workspace path (default: current directory)",
    ),
) -> None:
    """Index the current git repository for ask/review."""
    try:
        from pathlib import Path

        workspace = Workspace.discover(Path(path) if path else None)
    except WorkspaceError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    config = load_config()

    async def _run() -> None:
        providers = create_providers(config)
        try:
            db = open_index_db(workspace)
            indexer = Indexer(
                workspace,
                db,
                providers.embedder,
                max_file_bytes=config.max_file_bytes,
            )
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                console=console,
            ) as progress:
                task = progress.add_task("Indexing…", total=None)

                def on_progress(msg: str) -> None:
                    progress.update(task, description=msg)

                stats = await indexer.index(progress=on_progress)
            db.close()
            console.print(
                f"[green]Indexed[/green] {stats.files_indexed} files "
                f"({stats.chunks_upserted} chunks) in {stats.duration_seconds:.1f}s "
                f"— seen {stats.files_seen}, skipped {stats.files_skipped}"
            )
            console.print(f"Workspace: {workspace.root}")
        finally:
            await providers.aclose()

    try:
        asyncio.run(_run())
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]Index failed:[/red] {exc}")
        raise typer.Exit(1) from exc
