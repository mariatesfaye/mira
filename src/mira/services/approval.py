"""Explicit approval gate for write/exec actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ActionRequest:
    kind: str  # write | exec
    summary: str
    details: str = ""


class ApprovalGate(Protocol):
    def confirm(self, action: ActionRequest) -> bool: ...


class AlwaysDenyGate:
    def confirm(self, action: ActionRequest) -> bool:
        return False


class AlwaysAllowGate:
    """For trusted non-interactive scripts (`--yes`)."""

    def confirm(self, action: ActionRequest) -> bool:
        return True


class InteractiveApprovalGate:
    def __init__(self, prompt_fn: object | None = None) -> None:
        self._prompt_fn = prompt_fn

    def confirm(self, action: ActionRequest) -> bool:
        message = f"\n[{action.kind.upper()}] {action.summary}"
        if action.details:
            message += f"\n{action.details}"
        message += "\nApply this change? [y/N] "
        if self._prompt_fn is not None:
            answer = str(self._prompt_fn(message))  # type: ignore[operator]
        else:
            answer = input(message)
        return answer.strip().lower() in {"y", "yes"}
