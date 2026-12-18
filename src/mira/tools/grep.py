"""Ripgrep-backed search tool with secret deny-list enforcement."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from mira.tools.base import ToolResult, make_spec
from mira.workspace import SECRET_RG_GLOBS, PathEscapeError, Workspace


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

        path_arg = str(kwargs.get("path") or ".")
        try:
            search_root = self._workspace.resolve_path(path_arg)
        except PathEscapeError as exc:
            return ToolResult(ok=False, output="", error=str(exc))

        # Searching a single denied file must fail closed.
        if search_root.is_file() and self._workspace.is_denied(search_root):
            return ToolResult(
                ok=False,
                output="",
                error=f"Access denied: {path_arg}",
            )

        rg = shutil.which("rg")
        if rg is None:
            return self._fallback_grep(pattern, search_root, kwargs)

        max_results = int(kwargs.get("max_results") or 50)
        # Over-fetch then filter, in case secret files still match.
        fetch = max(max_results * 5, 50)
        cmd = [
            rg,
            "--line-number",
            "--no-heading",
            "--color",
            "never",
            "--hidden",
            "--max-count",
            str(fetch),
            "-e",
            pattern,
        ]
        for g in SECRET_RG_GLOBS:
            cmd.extend(["--glob", g])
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

        if result.returncode not in (0, 1):
            return ToolResult(
                ok=False,
                output=result.stdout,
                error=result.stderr.strip() or f"rg exited {result.returncode}",
            )

        filtered = self._filter_hit_lines(result.stdout.splitlines(), max_results)
        return ToolResult(ok=True, output="\n".join(filtered) or "(no matches)")

    def _filter_hit_lines(self, lines: list[str], max_results: int) -> list[str]:
        rel_lines: list[str] = []
        root = str(self._workspace.root) + "/"
        for line in lines:
            if line.startswith(root):
                line = line[len(root) :]
            # path:line:content — path may contain colons on Windows; use first two splits
            parts = line.split(":", 2)
            if len(parts) < 2:
                continue
            rel_path = parts[0]
            if self._workspace.is_denied_repo_path(rel_path):
                continue
            # Also reject hits whose resolved path escapes (symlink)
            resolved = self._workspace.try_resolve(rel_path)
            if resolved is None:
                continue
            if self._workspace.is_denied(resolved):
                continue
            rel_lines.append(line)
            if len(rel_lines) >= max_results:
                break
        return rel_lines

    def _fallback_grep(
        self,
        pattern: str,
        search_root: Path,
        kwargs: dict[str, Any],
    ) -> ToolResult:
        import re

        try:
            regex = re.compile(pattern)
        except re.error as exc:
            return ToolResult(ok=False, output="", error=f"Invalid pattern: {exc}")

        max_results = int(kwargs.get("max_results") or 50)
        hits: list[str] = []
        paths = [search_root] if search_root.is_file() else list(search_root.rglob("*"))
        for path in paths:
            if not path.is_file():
                continue
            # Resolve + deny before reading
            resolved = self._workspace.try_resolve(path)
            if resolved is None:
                continue
            if self._workspace.is_denied(resolved):
                continue
            try:
                if resolved.stat().st_size > 512_000:
                    continue
                text = resolved.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = self._workspace.relative_to_root(resolved)
            for i, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    hits.append(f"{rel}:{i}:{line}")
                    if len(hits) >= max_results:
                        return ToolResult(ok=True, output="\n".join(hits))
        return ToolResult(ok=True, output="\n".join(hits) or "(no matches)")
