"""Read-only filesystem tools with path sandboxing; gated writes only."""

from __future__ import annotations

from typing import Any

from mira.services.approval import ActionRequest, ApprovalGate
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
        skipped_outside = 0
        try:
            for child in sorted(path.iterdir(), key=lambda p: p.name):
                if self._workspace.is_denied(child):
                    continue
                rel = self._workspace.safe_relative(child)
                if rel is None:
                    # Outbound symlink or otherwise escapes workspace
                    skipped_outside += 1
                    continue
                # Prefer directory marker based on the link/entry itself when it's a dir
                # inside the workspace after resolve.
                try:
                    resolved = child.resolve()
                    is_dir = resolved.is_dir()
                except OSError:
                    skipped_outside += 1
                    continue
                suffix = "/" if is_dir else ""
                entries.append(f"{rel}{suffix}")
        except OSError as exc:
            return ToolResult(ok=False, output="", error=str(exc))

        output = "\n".join(entries)
        if skipped_outside:
            note = f"[mira: skipped {skipped_outside} entr(y/ies) outside workspace]"
            output = f"{output}\n{note}" if output else note
        return ToolResult(ok=True, output=output)


def write_file(
    workspace: Workspace,
    relative_path: str,
    content: str,
    approval: ApprovalGate,
    *,
    summary: str | None = None,
    details: str = "",
    max_bytes: int = 512_000,
) -> ToolResult:
    """
    Write a file only after ApprovalGate confirms.

    This is the sole public write API; there is no ungated write helper.
    """
    action = ActionRequest(
        kind="write",
        summary=summary or f"Write {relative_path}",
        details=details,
    )
    if not approval.confirm(action):
        return ToolResult(ok=False, output="", error="Approval denied")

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


# Back-compat alias name used in older call sites — still requires approval.
def write_file_safely(
    workspace: Workspace,
    relative_path: str,
    content: str,
    *,
    approval: ApprovalGate,
    max_bytes: int = 512_000,
    summary: str | None = None,
    details: str = "",
) -> ToolResult:
    return write_file(
        workspace,
        relative_path,
        content,
        approval,
        summary=summary,
        details=details,
        max_bytes=max_bytes,
    )
