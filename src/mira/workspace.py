"""Git workspace detection and path sandboxing."""

from __future__ import annotations

import re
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
    "id_ecdsa",
    "id_dsa",
)

SECRET_SUFFIXES = (
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".keystore",
)

# Globs suitable for ripgrep --glob '!…' exclusions.
SECRET_RG_GLOBS = (
    "!.env",
    "!.env.*",
    "!**/.env",
    "!**/.env.*",
    "!**/credentials.json",
    "!**/secrets.json",
    "!**/id_rsa",
    "!**/id_rsa.*",
    "!**/id_ed25519",
    "!**/id_ed25519.*",
    "!**/id_ecdsa",
    "!**/id_dsa",
    "!**/*.pem",
    "!**/*.key",
    "!**/*.p12",
    "!**/*.pfx",
    "!**/*.keystore",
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
            raise PathEscapeError(
                f"Path escapes workspace: {relative_or_absolute}"
            ) from exc
        return resolved

    def try_resolve(self, relative_or_absolute: str | Path) -> Path | None:
        try:
            return self.resolve_path(relative_or_absolute)
        except PathEscapeError:
            return None

    def relative_to_root(self, path: Path) -> str:
        return str(path.resolve().relative_to(self.root))

    def safe_relative(self, path: Path) -> str | None:
        """Return path relative to root, or None if it escapes / cannot resolve."""
        try:
            resolved = path.resolve()
            return str(resolved.relative_to(self.root))
        except (ValueError, OSError):
            return None

    def is_denied(self, path: Path | str) -> bool:
        """True if basename looks like a secret / credential file."""
        name = Path(path).name
        if name in SECRET_PATTERNS:
            return True
        if any(name.endswith(suffix) for suffix in SECRET_SUFFIXES):
            return True
        if name.startswith(".env"):
            return True
        # Common private-key filename variants: id_rsa, id_rsa.pub already suffix;
        # also block id_rsa.backup style without relying only on exact match.
        if re.match(r"^id_(rsa|ed25519|ecdsa|dsa)(\..+)?$", name):
            return True
        return False

    def is_denied_repo_path(self, rel_path: str) -> bool:
        """Deny check for a repo-relative path string (any path component)."""
        cleaned = rel_path.replace("\\", "/")
        # Strip only a leading "./" prefix — never lstrip('.'), which would
        # turn ".env" into "env" and bypass the deny list.
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        if cleaned in {"/dev/null", "dev/null", ""}:
            return False
        parts = Path(cleaned).parts
        for part in parts:
            if self.is_denied(Path(part)):
                return True
        return self.is_denied(Path(cleaned))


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
