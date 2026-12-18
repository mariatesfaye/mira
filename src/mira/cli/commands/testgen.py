"""mira testgen — generate tests with approval before write."""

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


def testgen_cmd(
    target: str = typer.Argument(..., help="Source file to generate tests for"),
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Skip interactive approval and write the file",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Print generated tests without writing",
    ),
    path: str | None = typer.Option(None, "--path", help="Workspace path"),
) -> None:
    """Generate tests for a file; write only after approval."""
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
            try:
                test_path, code = await orch.generate_tests(target)
            except PatchValidationError as exc:
                console.print(f"[red]Refusing to write tests:[/red] {exc}")
                raise typer.Exit(2) from exc
            console.print(f"[bold]Suggested path:[/bold] {test_path}")
            console.print(Syntax(code, "python", line_numbers=True, word_wrap=True))
            if dry_run:
                console.print("[dim]Dry run — not written.[/dim]")
                db.close()
                return
            try:
                wrote = orch.apply_text_file(
                    test_path,
                    code,
                    summary=f"Write generated tests to {test_path}",
                )
            except PatchValidationError as exc:
                console.print(f"[red]Refusing to write:[/red] {exc}")
                raise typer.Exit(2) from exc
            if wrote:
                console.print(f"[green]Wrote[/green] {test_path}")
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
        console.print(f"[red]testgen failed:[/red] {exc}")
        raise typer.Exit(1) from exc
