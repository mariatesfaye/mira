"""mira review — review git diffs."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from mira.config import load_config
from mira.domain.models import Severity
from mira.providers.registry import create_providers
from mira.services.indexer import open_index_db
from mira.services.orchestrator import Orchestrator
from mira.workspace import Workspace, WorkspaceError

console = Console()

SEVERITY_STYLE = {
    Severity.CRITICAL: "bold red",
    Severity.HIGH: "red",
    Severity.MEDIUM: "yellow",
    Severity.LOW: "cyan",
    Severity.INFO: "dim",
}


def review_cmd(
    staged: bool = typer.Option(False, "--staged", help="Review staged changes"),
    base: str | None = typer.Option(
        None,
        "--base",
        help="Review diff against revision/range (e.g. HEAD~1 or main...HEAD)",
    ),
    path: str | None = typer.Option(None, "--path", help="Workspace path"),
) -> None:
    """Review unstaged, staged, or ranged git changes."""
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
            orch = Orchestrator(
                workspace,
                config,
                providers.llm,
                providers.embedder,
                db,
            )
            result = await orch.review(staged=staged, base=base)
            console.print(Panel(result.summary, title="Summary", border_style="blue"))
            if result.redacted_paths:
                console.print(
                    "[yellow]Redacted secret paths:[/yellow] "
                    + ", ".join(result.redacted_paths)
                )
            if not result.findings:
                console.print("[green]No findings.[/green]")
            else:
                table = Table(title="Findings")
                table.add_column("Severity")
                table.add_column("Title")
                table.add_column("Location")
                table.add_column("Grounded")
                table.add_column("Description")
                for finding in result.findings:
                    loc = ""
                    if finding.path:
                        loc = finding.path
                        if finding.start_line:
                            loc += f":{finding.start_line}"
                            if finding.end_line and finding.end_line != finding.start_line:
                                loc += f"-{finding.end_line}"
                    table.add_row(
                        f"[{SEVERITY_STYLE.get(finding.severity, 'white')}]"
                        f"{finding.severity.value}[/]",
                        finding.title,
                        loc or "—",
                        "yes" if finding.supported else "NO",
                        finding.description[:200],
                    )
                console.print(table)
                for finding in result.findings:
                    if finding.suggestion:
                        console.print(
                            f"[dim]{finding.title}:[/dim] {finding.suggestion}"
                        )
            if result.model:
                console.print(f"[dim]Model: {result.model}[/dim]")
            db.close()
        finally:
            await providers.aclose()

    try:
        asyncio.run(_run())
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]Review failed:[/red] {exc}")
        raise typer.Exit(1) from exc
