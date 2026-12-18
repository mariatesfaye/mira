"""Read-only filesystem tools with path sandboxing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mira.tools.base import ToolResult, make_spec
from mira.workspace import PathEscapeError, Workspace


class ReadFileTool:
    def __init__(self, workspace: Workspace, max_bytes: int = 512_000) -> None:
        self._workspace = workspace
        self._max_bytes = max_bytes
        self.spec = make_spec(
            name="read_file",
            description="Read a text file from the workspace by relative path.",
            properties={
                "path": {"type": "string", "description": "Path relative to repo root"},
                "start_line": {
                    "type": "integer",
                    "description": "Optional 1-based start line",
                },
                "end_line": {
                    "type": "integer",
                    "description": "Optional 1-based end line (inclusive)",
                },
            },
            required=["path"],
        )

    def run(self, **kwargs: Any) -> ToolResult:
        path_str = str(kwargs.get("path", ""))
        try:
            path = self._workspace.resolve_path(path_str)
        except PathEscapeError as exc:
            return ToolResult(ok=False, output="", error=str(exc))
        if self._workspace.is_denied(path):
            return ToolResult(ok=False, output="", error=f"Access denied: {path_str}")
        if not path.is_file():
            return ToolResult(ok=False, output="", error=f"Not a file: {path_str}")
        size = path.stat().st_size
        if size > self._max_bytes:
            return ToolResult(
                ok=False,
                output="",
                error=f"File too large ({size} bytes > {self._max_bytes})",
            )
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return ToolResult(ok=False, output="", error=str(exc))

        start = kwargs.get("start_line")
        end = kwargs.get("end_line")
        if start is not None or end is not None:
            lines = text.splitlines()
            s = max(1, int(start or 1))
            e = min(len(lines), int(end or len(lines)))
            numbered = [f"{i}|{lines[i - 1]}" for i in range(s, e + 1)]
            return ToolResult(ok=True, output="\n".join(numbered))
        return ToolResult(ok=True, output=text)


class ListDirTool:
    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace
        self.spec = make_spec(
            name="list_dir",
            description="List entries in a directory under the workspace.",
            properties={
                "path": {
                    "type": "string",
                    "description": "Directory path relative to repo root (default '.')",
                },
            },
            required=[],
        )

    def run(self, **kwargs: Any) -> ToolResult:
        path_str = str(kwargs.get("path") or ".")
        try:
            path = self._workspace.resolve_path(path_str)
        except PathEscapeError as exc:
            return ToolResult(ok=False, output="", error=str(exc))
        if not path.is_dir():
            return ToolResult(ok=False, output="", error=f"Not a directory: {path_str}")
        entries: list[str] = []
        try:
            for child in sorted(path.iterdir(), key=lambda p: p.name):
                if self._workspace.is_denied(child):
                    continue
                suffix = "/" if child.is_dir() else ""
                rel = self._workspace.relative_to_root(child)
                entries.append(f"{rel}{suffix}")
        except OSError as exc:
            return ToolResult(ok=False, output="", error=str(exc))
        return ToolResult(ok=True, output="\n".join(entries))


def write_file_safely(
    workspace: Workspace,
    relative_path: str,
    content: str,
    *,
    max_bytes: int = 512_000,
) -> ToolResult:
    """Write a file after path checks. Caller must have approval."""
    try:
        path = workspace.resolve_path(relative_path)
    except PathEscapeError as exc:
        return ToolResult(ok=False, output="", error=str(exc))
    if workspace.is_denied(path):
        return ToolResult(ok=False, output="", error=f"Access denied: {relative_path}")
    data = content.encode("utf-8")
    if len(data) > max_bytes:
        return ToolResult(ok=False, output="", error="Content exceeds max size")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        return ToolResult(ok=False, output="", error=str(exc))
    return ToolResult(ok=True, output=f"Wrote {relative_path} ({len(data)} bytes)")


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
