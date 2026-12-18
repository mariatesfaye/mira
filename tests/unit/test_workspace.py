"""Workspace and sandbox tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from mira.workspace import PathEscapeError, Workspace, WorkspaceError


def test_discover_git_root(sample_repo: Path) -> None:
    ws = Workspace.discover(sample_repo / "src")
    assert ws.root == sample_repo.resolve()


def test_discover_fails_outside_git(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceError):
        Workspace.discover(tmp_path)


def test_path_sandbox_blocks_escape(sample_repo: Path) -> None:
    ws = Workspace.discover(sample_repo)
    with pytest.raises(PathEscapeError):
        ws.resolve_path("../outside.txt")


def test_denied_secrets(sample_repo: Path) -> None:
    ws = Workspace.discover(sample_repo)
    assert ws.is_denied(sample_repo / ".env")
    assert ws.is_denied(sample_repo / "id_rsa")
    assert not ws.is_denied(sample_repo / "src" / "auth.py")
    # Regression: must not strip leading dots from ".env" via lstrip
    assert ws.is_denied_repo_path(".env")
    assert ws.is_denied_repo_path("./.env")
    assert ws.is_denied_repo_path("config/.env.local")
    assert ws.is_denied_repo_path("secret.pem")
    assert not ws.is_denied_repo_path("src/app.py")
