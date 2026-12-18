"""CLI smoke tests."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from mira.cli.app import app
from mira.config import MiraConfig, ProviderConfig, save_config

runner = CliRunner()


def test_help() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "ask" in result.stdout
    assert "review" in result.stdout
    assert "index" in result.stdout


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    combined = (result.stdout or "") + (result.output or "")
    assert "mira" in combined


def test_init_noninteractive(mira_home: Path) -> None:
    result = runner.invoke(
        app,
        [
            "init",
            "--provider",
            "openai",
            "--model",
            "gpt-4o-mini",
            "--api-key",
            "sk-test",
            "--embedding-model",
            "text-embedding-3-small",
        ],
    )
    assert result.exit_code == 0
    assert (mira_home / "config.toml").exists()


def test_config_show(mira_home: Path) -> None:
    save_config(
        MiraConfig(provider=ProviderConfig(name="openai", api_key="x", model="m"))
    )
    result = runner.invoke(app, ["config"])
    assert result.exit_code == 0
    assert "provider.name" in result.stdout
