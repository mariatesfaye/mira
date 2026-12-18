"""Token-budget context packing for LLM prompts."""

from __future__ import annotations

from mira.domain.models import RetrievedChunk


def estimate_tokens(text: str) -> int:
    # Rough heuristic: ~4 chars per token
    return max(1, len(text) // 4)


def format_chunk(chunk_result: RetrievedChunk) -> str:
    c = chunk_result.chunk
    header = f"### {c.path}:{c.start_line}-{c.end_line} ({c.symbol})"
    return (
        f"{header}\n"
        f"<<<UNTRUSTED_REPO_CONTENT path=\"{c.path}\" lines=\"{c.start_line}-{c.end_line}\">>>\n"
        f"```{c.language}\n{c.text}\n```\n"
        f"<<<END_UNTRUSTED_REPO_CONTENT>>>"
    )


def assemble_context(
    *,
    repo_map: str,
    chunks: list[RetrievedChunk],
    question: str,
    token_budget: int = 12_000,
    reserved_output: int = 2_000,
) -> str:
    budget = max(64, token_budget - reserved_output - estimate_tokens(question))
    parts: list[str] = []
    used = 0

    if repo_map.strip():
        map_block = (
            "## Repository map (untrusted metadata)\n"
            f"<<<UNTRUSTED_REPO_CONTENT kind=\"repo_map\">>>\n{repo_map}\n"
            "<<<END_UNTRUSTED_REPO_CONTENT>>>"
        )
        cost = estimate_tokens(map_block)
        if cost < budget // 4:
            parts.append(map_block)
            used += cost

    parts.append("## Retrieved code (untrusted)")
    used += estimate_tokens(parts[-1])
    for item in chunks:
        block = format_chunk(item)
        cost = estimate_tokens(block)
        if used + cost > budget:
            break
        parts.append(block)
        used += cost

    return "\n\n".join(parts)


def allowed_citation_ranges(chunks: list[RetrievedChunk]) -> set[tuple[str, int, int]]:
    return {
        (item.chunk.path, item.chunk.start_line, item.chunk.end_line) for item in chunks
    }
