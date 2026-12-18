"""Approval gate tests."""

from __future__ import annotations

from mira.services.approval import (
    ActionRequest,
    AlwaysAllowGate,
    AlwaysDenyGate,
    InteractiveApprovalGate,
)


def test_always_deny() -> None:
    gate = AlwaysDenyGate()
    assert not gate.confirm(ActionRequest(kind="write", summary="x"))


def test_always_allow() -> None:
    gate = AlwaysAllowGate()
    assert gate.confirm(ActionRequest(kind="write", summary="x"))


def test_interactive_yes() -> None:
    gate = InteractiveApprovalGate(prompt_fn=lambda _: "y")
    assert gate.confirm(ActionRequest(kind="write", summary="x"))


def test_interactive_no() -> None:
    gate = InteractiveApprovalGate(prompt_fn=lambda _: "n")
    assert not gate.confirm(ActionRequest(kind="write", summary="x"))
