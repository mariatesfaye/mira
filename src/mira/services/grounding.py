"""Ground citations and review findings against known source ranges."""

from __future__ import annotations

import re
from dataclasses import replace

from mira.domain.models import Finding, RetrievedChunk

_CITATION_RE = re.compile(
    r"(?P<path>[\w./\\-]+\.[\w]+):(?P<start>\d+)(?:-(?P<end>\d+))?"
)


def chunk_ranges(chunks: list[RetrievedChunk]) -> list[tuple[str, int, int]]:
    return [(c.chunk.path, c.chunk.start_line, c.chunk.end_line) for c in chunks]


def citation_supported(
    path: str,
    start: int,
    end: int | None,
    ranges: list[tuple[str, int, int]],
) -> bool:
    end_line = end if end is not None else start
    for rpath, rstart, rend in ranges:
        if rpath != path:
            continue
        # Overlap with a retrieved range
        if start <= rend and end_line >= rstart:
            return True
    return False


def annotate_answer_citations(answer: str, chunks: list[RetrievedChunk]) -> str:
    """Append a grounding note for citations that are not in retrieved chunks."""
    ranges = chunk_ranges(chunks)
    unsupported: list[str] = []
    for match in _CITATION_RE.finditer(answer):
        path = match.group("path")
        start = int(match.group("start"))
        end_s = match.group("end")
        end = int(end_s) if end_s else None
        cite = match.group(0)
        if not citation_supported(path, start, end, ranges):
            if cite not in unsupported:
                unsupported.append(cite)
    if not unsupported:
        return answer
    note = (
        "\n\n[mira: unsupported citation(s) — not found in retrieved context: "
        + ", ".join(unsupported)
        + "]"
    )
    return answer + note


def parse_diff_hunk_lines(diff_text: str) -> dict[str, set[int]]:
    """
    Map path -> set of new-file line numbers touched by the diff (approximate).

    Uses @@ -a,b +c,d @@ hunk headers for the b/ (new) side.
    """
    result: dict[str, set[int]] = {}
    current: str | None = None
    new_line: int | None = None
    hunk_re = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s+@@")

    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
            result.setdefault(current, set())
            new_line = None
            continue
        if line.startswith("diff --git "):
            current = None
            new_line = None
            continue
        if current is None:
            continue
        hm = hunk_re.match(line)
        if hm:
            new_line = int(hm.group(1))
            continue
        if new_line is None:
            continue
        if line.startswith("+") and not line.startswith("+++"):
            result[current].add(new_line)
            new_line += 1
        elif line.startswith("-") and not line.startswith("---"):
            # deleted line — does not advance new-file cursor
            continue
        elif line.startswith("\\"):
            continue
        else:
            # context line
            result[current].add(new_line)
            new_line += 1
    return result


def ground_findings(
    findings: list[Finding],
    *,
    diff_text: str,
    changed_paths: list[str],
) -> list[Finding]:
    """Mark findings unsupported when path/lines are not evidenced by the diff."""
    hunk_lines = parse_diff_hunk_lines(diff_text)
    path_set = set(changed_paths) | set(hunk_lines.keys())
    grounded: list[Finding] = []
    for finding in findings:
        supported = True
        reason = ""
        if finding.path:
            if finding.path not in path_set:
                supported = False
                reason = "path not present in diff"
            elif finding.start_line is not None:
                lines = hunk_lines.get(finding.path, set())
                end = finding.end_line or finding.start_line
                # If we have hunk line info, require overlap; empty hunks → path-only OK
                if lines:
                    overlap = any(finding.start_line <= ln <= end for ln in lines)
                    if not overlap:
                        supported = False
                        reason = "line range not in changed hunks"
        else:
            # No path — keep as supported only for informational findings without location
            supported = finding.severity.value == "info"

        if supported:
            grounded.append(finding)
        else:
            desc = finding.description
            if reason:
                desc = f"{desc} [mira: unsupported — {reason}]"
            grounded.append(
                replace(
                    finding,
                    description=desc,
                    supported=False,
                    title=f"[unsupported] {finding.title}",
                )
            )
    return grounded
