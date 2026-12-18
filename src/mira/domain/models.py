"""Pure domain models — no I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class ToolKind(StrEnum):
    READ = "read"
    WRITE = "write"
    EXEC = "exec"


@dataclass(frozen=True)
class Message:
    role: Role
    content: str
    name: str | None = None
    tool_call_id: str | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    kind: ToolKind = ToolKind.READ


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class CompletionUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class Completion:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    usage: CompletionUsage = field(default_factory=CompletionUsage)


@dataclass(frozen=True)
class StreamEvent:
    type: str  # "text" | "tool_call" | "done"
    text: str = ""
    tool_call: ToolCall | None = None


@dataclass(frozen=True)
class CodeChunk:
    id: str
    path: str
    symbol: str
    start_line: int
    end_line: int
    language: str
    text: str
    content_hash: str
    embedding: list[float] | None = None


@dataclass(frozen=True)
class RetrievedChunk:
    chunk: CodeChunk
    score: float
    source: str  # "semantic" | "keyword" | "rrf"


@dataclass(frozen=True)
class Finding:
    severity: Severity
    title: str
    description: str
    path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    suggestion: str | None = None
    supported: bool = True  # False = not grounded in diff/context


@dataclass(frozen=True)
class DiffReview:
    findings: list[Finding]
    summary: str
    model: str = ""
    redacted_paths: list[str] | None = None


@dataclass(frozen=True)
class PatchProposal:
    path: str
    unified_diff: str
    description: str
    new_content: str = ""
    valid: bool = True
    validation_error: str | None = None


@dataclass(frozen=True)
class IndexStats:
    files_seen: int = 0
    files_indexed: int = 0
    files_skipped: int = 0
    chunks_upserted: int = 0
    duration_seconds: float = 0.0
    embeddings_written: int = 0
    embeddings_skipped: bool = False


@dataclass(frozen=True)
class SessionTurn:
    role: Role
    content: str


@dataclass
class ChatSession:
    id: str
    workspace_root: str
    turns: list[SessionTurn] = field(default_factory=list)
