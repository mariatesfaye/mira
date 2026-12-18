"""Mira CLI entrypoint."""

from __future__ import annotations

import typer
from rich.console import Console

from mira import __version__
from mira.cli.commands import ask, config_cmd, improve, index, init, review, testgen

app = typer.Typer(
    name="mira",
    help="Mira — AI engineering companion for exploring, asking, and reviewing code.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()

app.command("init")(init.init_cmd)
app.command("index")(index.index_cmd)
app.command("ask")(ask.ask_cmd)
app.command("review")(review.review_cmd)
app.command("config")(config_cmd.config_cmd)
app.command("testgen")(testgen.testgen_cmd)
app.command("improve")(improve.improve_cmd)


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"mira {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        help="Show version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """Mira — AI engineering companion."""


if __name__ == "__main__":
    app()
