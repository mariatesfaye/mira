"""Tool protocol and result types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from mira.domain.models import ToolKind, ToolSpec


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    output: str
    error: str | None = None


class Tool(Protocol):
    @property
    def spec(self) -> ToolSpec: ...

    def run(self, **kwargs: Any) -> ToolResult: ...


def make_spec(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str] | None = None,
    kind: ToolKind = ToolKind.READ,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=description,
        kind=kind,
        parameters={
            "type": "object",
            "properties": properties,
            "required": required or [],
        },
    )
