"""Git read-only helpers via subprocess (no shell)."""

from __future__ import annotations

import re
import subprocess
from typing import Any

from mira.tools.base import ToolResult, make_spec
from mira.workspace import Workspace

# Safe revision / range tokens for `git diff <base>`
_SAFE_REV_RE = re.compile(
    r"^(?:"
    r"[A-Za-z0-9._/-]+"  # branch, tag, path-ish ref
    r"(?:\.\.\.?[A-Za-z0-9._/-]+)?"  # A...B or A..B
    r"|HEAD(?:~\d+|_\w+)?"
    r"|[0-9a-fA-F]{7,40}"  # short/full sha
    r")$"
)


def run_git(workspace: Workspace, args: list[str], timeout: float = 30.0) -> ToolResult:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=workspace.root,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ToolResult(ok=False, output="", error="git timed out")
    except OSError as exc:
        return ToolResult(ok=False, output="", error=str(exc))
    if result.returncode != 0:
        return ToolResult(
            ok=False,
            output=result.stdout,
            error=result.stderr.strip() or f"git exited {result.returncode}",
        )
    return ToolResult(ok=True, output=result.stdout)


def list_tracked_files(workspace: Workspace) -> list[str]:
    result = run_git(workspace, ["ls-files", "-z"])
    if not result.ok:
        return []
    return [p for p in result.output.split("\0") if p]


def validate_git_revision(base: str) -> str:
    """Reject option-like or otherwise unsafe git revision arguments."""
    value = base.strip()
    if not value:
        raise ValueError("git revision must not be empty")
    if value.startswith("-"):
        raise ValueError(f"git revision must not look like an option: {base!r}")
    if any(ch.isspace() for ch in value):
        raise ValueError(f"git revision must not contain whitespace: {base!r}")
    if not _SAFE_REV_RE.match(value):
        raise ValueError(f"unsupported git revision/range: {base!r}")
    return value


def git_diff(
    workspace: Workspace,
    *,
    staged: bool = False,
    base: str | None = None,
) -> ToolResult:
    args = ["diff", "--no-color"]
    if staged:
        args.append("--cached")
    elif base:
        try:
            safe = validate_git_revision(base)
        except ValueError as exc:
            return ToolResult(ok=False, output="", error=str(exc))
        # Revision first, then `--` so nothing after can be treated as a path/flag.
        args.extend([safe, "--"])
    return run_git(workspace, args)


def git_status(workspace: Workspace) -> ToolResult:
    return run_git(workspace, ["status", "--short"])


class GitStatusTool:
    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace
        self.spec = make_spec(
            name="git_status",
            description="Show short git status for the workspace.",
            properties={},
            required=[],
        )

    def run(self, **kwargs: Any) -> ToolResult:
        return git_status(self._workspace)


class GitDiffTool:
    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace
        self.spec = make_spec(
            name="git_diff",
            description="Show git diff. Use staged=true for staged changes, or base for a range.",
            properties={
                "staged": {"type": "boolean", "description": "Show staged diff"},
                "base": {
                    "type": "string",
                    "description": "Optional revision/range, e.g. HEAD~1 or main...HEAD",
                },
            },
            required=[],
        )

    def run(self, **kwargs: Any) -> ToolResult:
        staged = bool(kwargs.get("staged", False))
        base = kwargs.get("base")
        return git_diff(self._workspace, staged=staged, base=str(base) if base else None)


class GitLogTool:
    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace
        self.spec = make_spec(
            name="git_log",
            description="Show recent git commits.",
            properties={
                "n": {"type": "integer", "description": "Number of commits (default 10)"},
            },
            required=[],
        )

    def run(self, **kwargs: Any) -> ToolResult:
        n = int(kwargs.get("n") or 10)
        if n < 1 or n > 100:
            return ToolResult(ok=False, output="", error="n must be between 1 and 100")
        return run_git(
            self._workspace,
            ["log", f"-n{n}", "--oneline", "--no-color"],
        )
