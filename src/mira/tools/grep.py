"""Ripgrep-backed search tool."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from mira.tools.base import ToolResult, make_spec
from mira.workspace import Workspace


class GrepTool:
    def __init__(self, workspace: Workspace, timeout: float = 30.0) -> None:
        self._workspace = workspace
        self._timeout = timeout
        self.spec = make_spec(
            name="grep",
            description="Search the repository with ripgrep for a regex/pattern.",
            properties={
                "pattern": {"type": "string", "description": "Search pattern"},
                "path": {
                    "type": "string",
                    "description": "Optional subdirectory or file to search",
                },
                "glob": {
                    "type": "string",
                    "description": "Optional glob filter, e.g. '*.py'",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum matching lines to return (default 50)",
                },
            },
            required=["pattern"],
        )

    def run(self, **kwargs: Any) -> ToolResult:
        pattern = str(kwargs.get("pattern", ""))
        if not pattern:
            return ToolResult(ok=False, output="", error="pattern is required")
        rg = shutil.which("rg")
        if rg is None:
            return self._fallback_grep(pattern, kwargs)

        path_arg = str(kwargs.get("path") or ".")
        try:
            search_root = self._workspace.resolve_path(path_arg)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(ok=False, output="", error=str(exc))

        max_results = int(kwargs.get("max_results") or 50)
        cmd = [
            rg,
            "--line-number",
            "--no-heading",
            "--color",
            "never",
            "--max-count",
            str(max_results),
            "-e",
            pattern,
        ]
        glob = kwargs.get("glob")
        if glob:
            cmd.extend(["--glob", str(glob)])
        cmd.append(str(search_root))

        try:
            result = subprocess.run(
                cmd,
                cwd=self._workspace.root,
                capture_output=True,
                text=True,
                timeout=self._timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ToolResult(ok=False, output="", error="grep timed out")
        except OSError as exc:
            return ToolResult(ok=False, output="", error=str(exc))

        # rg exit 1 = no matches
        if result.returncode not in (0, 1):
            return ToolResult(
                ok=False,
                output=result.stdout,
                error=result.stderr.strip() or f"rg exited {result.returncode}",
            )
        lines = result.stdout.splitlines()[:max_results]
        # Make paths relative
        rel_lines: list[str] = []
        root = str(self._workspace.root) + "/"
        for line in lines:
            if line.startswith(root):
                line = line[len(root) :]
            rel_lines.append(line)
        return ToolResult(ok=True, output="\n".join(rel_lines) or "(no matches)")

    def _fallback_grep(self, pattern: str, kwargs: dict[str, Any]) -> ToolResult:
        """Simple Python fallback when rg is unavailable."""
        import re

        try:
            regex = re.compile(pattern)
        except re.error as exc:
            return ToolResult(ok=False, output="", error=f"Invalid pattern: {exc}")

        path_arg = str(kwargs.get("path") or ".")
        try:
            search_root = self._workspace.resolve_path(path_arg)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(ok=False, output="", error=str(exc))

        max_results = int(kwargs.get("max_results") or 50)
        hits: list[str] = []
        paths = [search_root] if search_root.is_file() else list(search_root.rglob("*"))
        for path in paths:
            if not path.is_file() or self._workspace.is_denied(path):
                continue
            try:
                if path.stat().st_size > 512_000:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = self._workspace.relative_to_root(path)
            for i, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    hits.append(f"{rel}:{i}:{line}")
                    if len(hits) >= max_results:
                        return ToolResult(ok=True, output="\n".join(hits))
        return ToolResult(ok=True, output="\n".join(hits) or "(no matches)")
