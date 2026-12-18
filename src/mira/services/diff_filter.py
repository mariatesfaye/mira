"""Filter git diffs so denied/secret paths never reach LLM prompts."""

from __future__ import annotations

import re

from mira.workspace import Workspace

_DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_PLUS_RE = re.compile(r"^\+\+\+ b/(.+)$")
_MINUS_RE = re.compile(r"^--- a/(.+)$")


def path_from_diff_header(line: str) -> tuple[str | None, str | None]:
    """Return (a_path, b_path) from a diff --git header line."""
    match = _DIFF_GIT_RE.match(line)
    if match:
        return match.group(1), match.group(2)
    return None, None


def is_secret_diff_path(workspace: Workspace, path: str | None) -> bool:
    if path is None or path in {"/dev/null", "dev/null"}:
        return False
    return workspace.is_denied_repo_path(path)


def filter_secret_diff(workspace: Workspace, diff_text: str) -> tuple[str, list[str]]:
    """
    Remove file hunks that touch denied secret paths.

    Returns (filtered_diff, list_of_redacted_paths).
    Handles added, modified, deleted, and renamed files.
    """
    if not diff_text.strip():
        return "", []

    lines = diff_text.splitlines(keepends=True)
    out: list[str] = []
    redacted: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("diff --git "):
            a_path, b_path = path_from_diff_header(line.rstrip("\n"))
            # Collect this file's block until next diff --git or EOF
            block_start = i
            i += 1
            while i < len(lines) and not lines[i].startswith("diff --git "):
                i += 1
            block = lines[block_start:i]
            # Also inspect --- / +++ inside block for renames
            paths = {p for p in (a_path, b_path) if p}
            for bline in block:
                m_plus = _PLUS_RE.match(bline.rstrip("\n"))
                m_minus = _MINUS_RE.match(bline.rstrip("\n"))
                if m_plus:
                    paths.add(m_plus.group(1))
                if m_minus:
                    paths.add(m_minus.group(1))

            secret_paths = sorted(p for p in paths if is_secret_diff_path(workspace, p))
            if secret_paths:
                for p in secret_paths:
                    if p not in redacted:
                        redacted.append(p)
                label = ", ".join(secret_paths)
                out.append(
                    f"diff --git a/{secret_paths[0]} b/{secret_paths[0]}\n"
                    f"# [mira: redacted secret path(s): {label}]\n"
                )
            else:
                out.extend(block)
            continue
        # Preamble (rare) — keep unless it somehow includes secrets
        out.append(line)
        i += 1

    return "".join(out), redacted


def paths_from_diff(diff_text: str) -> list[str]:
    """Ordered unique paths from a unified diff (b/ side preferred)."""
    paths: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            paths.append(line[6:])
        elif line.startswith("diff --git "):
            _a, b = path_from_diff_header(line)
            if b:
                paths.append(b)
    seen: set[str] = set()
    out: list[str] = []
    for p in paths:
        if p not in seen and p not in {"/dev/null", "dev/null"}:
            seen.add(p)
            out.append(p)
    return out
