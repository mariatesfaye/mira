"""mira index — build or refresh the repository index."""

from __future__ import annotations

import asyncio
from typing import Any

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from mira.config import load_config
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
        embedder: Any | None = None
        providers: Any | None = None
        try:
            from mira.providers.registry import create_providers

            providers = create_providers(config)
            embedder = providers.embedder
        except Exception as exc:  # noqa: BLE001
            console.print(
                f"[yellow]Embeddings unavailable ({exc}); "
                "indexing chunks only (keyword retrieval).[/yellow]"
            )

        try:
            db = open_index_db(workspace)
            indexer = Indexer(
                workspace,
                db,
                embedder,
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
            if stats.embeddings_written:
                console.print(
                    f"Embeddings written: {stats.embeddings_written}"
                )
            elif stats.embeddings_skipped:
                console.print(
                    "[dim]No embeddings stored "
                    "(provider missing/unauthorized). Keyword retrieval still works.[/dim]"
                )
            console.print(f"Workspace: {workspace.root}")
        finally:
            if providers is not None:
                await providers.aclose()

    try:
        asyncio.run(_run())
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]Index failed:[/red] {exc}")
        raise typer.Exit(1) from exc
