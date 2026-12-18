"""Git workspace detection and path sandboxing."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

SECRET_PATTERNS = (
    ".env",
    ".env.local",
    ".env.production",
    "credentials.json",
    "secrets.json",
    "id_rsa",
    "id_ed25519",
)

SECRET_SUFFIXES = (
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".keystore",
)


@dataclass(frozen=True)
class Workspace:
    root: Path

    @classmethod
    def discover(cls, start: Path | None = None) -> Workspace:
        start = (start or Path.cwd()).resolve()
        root = _find_git_root(start)
        if root is None:
            raise WorkspaceError(f"Not inside a git repository: {start}")
        return cls(root=root)

    def resolve_path(self, relative_or_absolute: str | Path) -> Path:
        """Resolve a path and ensure it stays inside the workspace root."""
        candidate = Path(relative_or_absolute)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        resolved = candidate.resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise PathEscapeError(f"Path escapes workspace: {relative_or_absolute}") from exc
        return resolved

    def relative_to_root(self, path: Path) -> str:
        return str(path.resolve().relative_to(self.root))

    def is_denied(self, path: Path) -> bool:
        name = path.name
        if name in SECRET_PATTERNS:
            return True
        if any(name.endswith(suffix) for suffix in SECRET_SUFFIXES):
            return True
        # Nested .env* files
        if name.startswith(".env"):
            return True
        return False


class WorkspaceError(Exception):
    pass


class PathEscapeError(WorkspaceError):
    pass


def _find_git_root(start: Path) -> Path | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=start,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return Path(result.stdout.strip()).resolve()
