"""Filesystem and git tool tests."""

from __future__ import annotations

from pathlib import Path

from mira.tools.filesystem import ListDirTool, ReadFileTool
from mira.tools.git import git_status, list_tracked_files
from mira.tools.grep import GrepTool
from mira.workspace import Workspace


def test_read_file(sample_repo: Path) -> None:
    ws = Workspace.discover(sample_repo)
    tool = ReadFileTool(ws)
    result = tool.run(path="src/util.py")
    assert result.ok
    assert "def add" in result.output


def test_read_denied_env(sample_repo: Path) -> None:
    ws = Workspace.discover(sample_repo)
    tool = ReadFileTool(ws)
    result = tool.run(path=".env")
    assert not result.ok


def test_list_dir(sample_repo: Path) -> None:
    ws = Workspace.discover(sample_repo)
    tool = ListDirTool(ws)
    result = tool.run(path="src")
    assert result.ok
    assert "auth.py" in result.output


def test_grep(sample_repo: Path) -> None:
    ws = Workspace.discover(sample_repo)
    tool = GrepTool(ws)
    result = tool.run(pattern="hash_password")
    assert result.ok
    assert "auth.py" in result.output


def test_git_helpers(sample_repo: Path) -> None:
    ws = Workspace.discover(sample_repo)
    files = list_tracked_files(ws)
    assert "src/auth.py" in files
    status = git_status(ws)
    assert status.ok
