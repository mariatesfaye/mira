"""mira improve — propose a patch for a file; apply with approval."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.syntax import Syntax

from mira.config import load_config
from mira.providers.registry import create_providers
from mira.services.approval import AlwaysAllowGate, InteractiveApprovalGate
from mira.services.indexer import open_index_db
from mira.services.orchestrator import Orchestrator
from mira.services.patch_validate import PatchValidationError
from mira.workspace import Workspace, WorkspaceError

console = Console()


def improve_cmd(
    target: str = typer.Argument(..., help="File to improve"),
    instruction: str = typer.Option(
        ...,
        "--instruction",
        "-i",
        help="What to change",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Apply without prompting"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show diff only"),
    path: str | None = typer.Option(None, "--path", help="Workspace path"),
) -> None:
    """Propose (and optionally apply) an improvement to a single file."""
    try:
        workspace = Workspace.discover(Path(path) if path else None)
    except WorkspaceError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    config = load_config()
    gate = AlwaysAllowGate() if yes else InteractiveApprovalGate()

    async def _run() -> None:
        providers = create_providers(config)
        try:
            db = open_index_db(workspace)
            orch = Orchestrator(
                workspace,
                config,
                providers.llm,
                providers.embedder,
                db,
                approval=gate,
            )
            proposal = await orch.propose_patch(instruction, target)
            if not proposal.valid:
                console.print(
                    f"[red]Refusing to apply:[/red] {proposal.validation_error}"
                )
                raise typer.Exit(2)
            if not proposal.unified_diff.strip():
                console.print("[yellow]No changes proposed.[/yellow]")
                db.close()
                return
            console.print(Syntax(proposal.unified_diff, "diff", line_numbers=False))
            if dry_run:
                console.print("[dim]Dry run — not applied.[/dim]")
                db.close()
                return

            try:
                wrote = orch.apply_patch(proposal)
            except PatchValidationError as exc:
                console.print(f"[red]Refusing to apply:[/red] {exc}")
                raise typer.Exit(2) from exc
            if wrote:
                console.print(f"[green]Applied[/green] changes to {target}")
            else:
                console.print("[yellow]Skipped — approval denied.[/yellow]")
            db.close()
        finally:
            await providers.aclose()

    try:
        asyncio.run(_run())
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]improve failed:[/red] {exc}")
        raise typer.Exit(1) from exc
