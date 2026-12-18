"""Validate LLM-proposed file contents before apply."""

from __future__ import annotations

import re
from dataclasses import dataclass


class PatchValidationError(ValueError):
    """Raised when proposed content must not be applied."""


_FENCE_RE = re.compile(r"```(?:[\w.+-]*)\n(.*?)```", re.DOTALL)
_PROSE_HINTS = re.compile(
    r"^(sure[,.]?\s|here(?:'s| is)\s|i (?:have |'?ve )?(?:updated|changed|modified)|"
    r"the (?:file|code) (?:has been|is now)|done[.!]?\s*$|as requested)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ValidatedContent:
    content: str
    source: str  # "fenced" | "raw_code"


def extract_fenced_code(text: str) -> str | None:
    match = _FENCE_RE.search(text)
    if match:
        return match.group(1).strip("\n")
    return None


def looks_like_prose(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    lines = [ln for ln in stripped.splitlines() if ln.strip()]
    if not lines:
        return True
    # Single short sentence without code-ish tokens
    if len(lines) <= 2 and len(stripped) < 200:
        if _PROSE_HINTS.search(stripped):
            return True
        code_markers = ("def ", "class ", "function ", "import ", "export ", "{", "}", ";")
        if not any(m in stripped for m in code_markers) and "```" not in stripped:
            # Mostly words / punctuation
            wordish = re.fullmatch(r"[\w\s.,!?'\"\-]+", stripped)
            if wordish:
                return True
    return False


def validate_proposed_content(
    raw_response: str,
    *,
    original: str | None = None,
    require_fence: bool = True,
) -> ValidatedContent:
    """
    Extract and validate content from an LLM response.

    - Prefer a fenced code block.
    - Never fall back to the entire prose response.
    - Reject empty / prose-only / identical-to-empty garbage.
    """
    fenced = extract_fenced_code(raw_response)
    if fenced is not None:
        content = fenced
        source = "fenced"
    elif require_fence:
        raise PatchValidationError(
            "Model response did not include a fenced code block; refusing to apply."
        )
    else:
        # Only allow raw if it clearly looks like code (not used for improve by default)
        if looks_like_prose(raw_response):
            raise PatchValidationError("Model response looks like prose; refusing to apply.")
        content = raw_response
        source = "raw_code"

    if content.strip() == "":
        raise PatchValidationError("Proposed content is empty; refusing to apply.")

    if looks_like_prose(content):
        raise PatchValidationError(
            "Extracted content looks like prose, not source code; refusing to apply."
        )

    # Guard: tiny response that equals a conversational phrase
    if len(content.strip()) < 8 and original and len(original) > 40:
        raise PatchValidationError(
            "Proposed content is suspiciously short compared to the original file."
        )

    return ValidatedContent(content=content, source=source)
