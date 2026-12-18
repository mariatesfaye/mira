"""mira ask — question answering over the indexed repo."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console

from mira.config import load_config
from mira.providers.registry import create_providers
from mira.services.indexer import open_index_db
from mira.services.orchestrator import Orchestrator
from mira.workspace import Workspace, WorkspaceError

console = Console()


def ask_cmd(
    question: str = typer.Argument(..., help="Question about the codebase"),
    session: str | None = typer.Option(
        None,
        "--session",
        "-s",
        help="Session id for multi-turn chat (created if new)",
    ),
    path: str | None = typer.Option(None, "--path", help="Workspace path"),
) -> None:
    """Ask a question about the current repository."""
    try:
        workspace = Workspace.discover(Path(path) if path else None)
    except WorkspaceError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    config = load_config()

    async def _run() -> None:
        providers = create_providers(config)
        try:
            db = open_index_db(workspace)
            if db.count_chunks() == 0:
                console.print(
                    "[yellow]Index is empty.[/yellow] Run [bold]mira index[/bold] first "
                    "(falling back to keyword-only retrieval)."
                )
            orch = Orchestrator(
                workspace,
                config,
                providers.llm,
                providers.embedder,
                db,
            )
            sid = session
            if sid is None:
                # single-turn; no persistence unless requested
                pass
            else:
                if db.load_session(sid) is None:
                    db.create_session(sid, str(workspace.root))
                    console.print(f"[dim]Session {sid}[/dim]")

            def on_token(text: str) -> None:
                console.print(text, end="")

            answer = await orch.ask(question, session_id=sid, on_token=on_token)
            console.print()
            # If streaming already printed, skip re-print; otherwise show markdown
            if not answer:
                console.print("[yellow]Empty response[/yellow]")
            db.close()
        finally:
            await providers.aclose()

    try:
        asyncio.run(_run())
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]Ask failed:[/red] {exc}")
        raise typer.Exit(1) from exc
