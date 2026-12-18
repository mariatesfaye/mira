"""Task orchestrator for ask / review / testgen."""

from __future__ import annotations

import difflib
import json
import re
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any, Protocol

from mira.config import MiraConfig
from mira.domain.models import (
    Completion,
    DiffReview,
    Finding,
    Message,
    PatchProposal,
    Role,
    Severity,
    StreamEvent,
    ToolSpec,
)
from mira.services.approval import AlwaysDenyGate, ApprovalGate
from mira.services.context import assemble_context
from mira.services.diff_filter import filter_secret_diff, paths_from_diff
from mira.services.grounding import annotate_answer_citations, ground_findings
from mira.services.patch_validate import PatchValidationError, validate_proposed_content
from mira.services.prompts import load_prompt, render
from mira.services.retriever import Retriever, SupportsEmbed
from mira.storage.db import IndexDatabase
from mira.tools.filesystem import ReadFileTool, write_file
from mira.tools.git import git_diff
from mira.workspace import Workspace


class SupportsLLM(Protocol):
    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> Completion: ...

    def stream(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.2,
    ) -> Any: ...


class Orchestrator:
    def __init__(
        self,
        workspace: Workspace,
        config: MiraConfig,
        llm: SupportsLLM,
        embedder: SupportsEmbed | None,
        db: IndexDatabase,
        *,
        approval: ApprovalGate | None = None,
    ) -> None:
        self.workspace = workspace
        self.config = config
        self.llm = llm
        self.embedder = embedder
        self.db = db
        self.approval = approval or AlwaysDenyGate()
        self.retriever = Retriever(
            workspace,
            db,
            embedder,
            max_chunks=config.max_chunks_per_query,
        )
        self._read = ReadFileTool(workspace, max_bytes=config.max_file_bytes)

    async def ask(
        self,
        question: str,
        *,
        session_id: str | None = None,
        on_token: Callable[[str], None] | None = None,
    ) -> str:
        retrieved = await self.retriever.retrieve(question)
        repo_map = self.retriever.repo_map(self.config.repo_map_token_budget)
        context = assemble_context(
            repo_map=repo_map,
            chunks=retrieved,
            question=question,
            token_budget=self.config.context_token_budget,
        )
        system = load_prompt("system.md")
        user = render(load_prompt("ask.md"), context=context, question=question)

        messages: list[Message] = [
            Message(role=Role.SYSTEM, content=system),
        ]
        if session_id:
            session = self.db.load_session(session_id)
            if session:
                for turn in session.turns[-8:]:
                    messages.append(Message(role=turn.role, content=turn.content))
        messages.append(Message(role=Role.USER, content=user))

        if on_token is not None and hasattr(self.llm, "stream"):
            parts: list[str] = []
            stream = self.llm.stream(messages)
            async for event in stream:
                if isinstance(event, StreamEvent) and event.type == "text" and event.text:
                    parts.append(event.text)
                    on_token(event.text)
            answer = "".join(parts)
        else:
            completion = await self.llm.complete(messages)
            answer = completion.content
            if on_token and answer:
                on_token(answer)

        answer = annotate_answer_citations(answer, retrieved)

        if session_id:
            if self.db.load_session(session_id) is None:
                self.db.create_session(session_id, str(self.workspace.root))
            self.db.append_turn(session_id, Role.USER, question)
            self.db.append_turn(session_id, Role.ASSISTANT, answer)
        return answer

    async def review(
        self,
        *,
        staged: bool = False,
        base: str | None = None,
    ) -> DiffReview:
        diff_result = git_diff(self.workspace, staged=staged, base=base)
        if not diff_result.ok:
            raise RuntimeError(diff_result.error or "Failed to get git diff")
        raw_diff = diff_result.output.strip()
        if not raw_diff:
            return DiffReview(findings=[], summary="No changes to review.", model="")

        diff_text, redacted = filter_secret_diff(self.workspace, raw_diff)
        if not diff_text.strip() and redacted:
            return DiffReview(
                findings=[],
                summary=(
                    "All changed paths were redacted as secrets; nothing safe to review. "
                    f"Redacted: {', '.join(redacted)}"
                ),
                model="",
                redacted_paths=redacted,
            )

        changed_paths = [
            p
            for p in paths_from_diff(diff_text)
            if not self.workspace.is_denied_repo_path(p)
        ]
        context_parts: list[str] = []
        for rel in changed_paths[:8]:
            result = self._read.run(path=rel)
            if result.ok:
                snippet = result.output
                if len(snippet) > 4000:
                    snippet = snippet[:4000] + "\n… truncated …"
                context_parts.append(
                    f"### {rel}\n"
                    f"<<<UNTRUSTED_REPO_CONTENT path=\"{rel}\">>>\n"
                    f"```\n{snippet}\n```\n"
                    f"<<<END_UNTRUSTED_REPO_CONTENT>>>"
                )

        prompt = render(
            load_prompt("review.md"),
            diff=diff_text[:80_000],
            context="\n\n".join(context_parts) or "(none)",
        )
        if redacted:
            prompt += (
                "\n\nNote: the following secret paths were redacted from the diff and "
                f"must not be discussed: {', '.join(redacted)}."
            )
        messages = [
            Message(role=Role.SYSTEM, content=load_prompt("system.md")),
            Message(role=Role.USER, content=prompt),
        ]
        completion = await self.llm.complete(messages, temperature=0.1)
        findings = ground_findings(
            _parse_findings(completion.content),
            diff_text=diff_text,
            changed_paths=changed_paths,
        )
        summary = _extract_summary(completion.content)
        if redacted:
            summary += f"\n\n[mira: redacted secret paths: {', '.join(redacted)}]"
        return DiffReview(
            findings=findings,
            summary=summary,
            model=completion.model,
            redacted_paths=redacted,
        )

    async def generate_tests(self, path: str) -> tuple[str, str]:
        """Return (suggested_test_path, test_source). Raises PatchValidationError."""
        result = self._read.run(path=path)
        if not result.ok:
            raise RuntimeError(result.error or f"Cannot read {path}")
        prompt = render(
            load_prompt("testgen.md"),
            path=path,
            code=result.output[:30_000],
        )
        messages = [
            Message(role=Role.SYSTEM, content=load_prompt("system.md")),
            Message(role=Role.USER, content=prompt),
        ]
        completion = await self.llm.complete(messages, temperature=0.2)
        validated = validate_proposed_content(completion.content, require_fence=True)
        test_path = _suggest_test_path(path)
        return test_path, validated.content

    async def propose_patch(self, instruction: str, path: str) -> PatchProposal:
        result = self._read.run(path=path)
        if not result.ok:
            raise RuntimeError(result.error or f"Cannot read {path}")
        prompt = render(
            load_prompt("improve.md"),
            path=path,
            instruction=instruction,
            code=result.output[:30_000],
        )
        messages = [
            Message(role=Role.SYSTEM, content=load_prompt("system.md")),
            Message(role=Role.USER, content=prompt),
        ]
        completion = await self.llm.complete(messages, temperature=0.2)
        try:
            validated = validate_proposed_content(
                completion.content,
                original=result.output,
                require_fence=True,
            )
        except PatchValidationError as exc:
            return PatchProposal(
                path=path,
                unified_diff="",
                description=instruction,
                new_content="",
                valid=False,
                validation_error=str(exc),
            )

        old_lines = result.output.splitlines(keepends=True)
        new_lines = validated.content.splitlines(keepends=True)
        diff = "".join(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            )
        )
        return PatchProposal(
            path=path,
            unified_diff=diff,
            description=instruction,
            new_content=validated.content,
            valid=True,
        )

    def apply_patch(self, proposal: PatchProposal, new_content: str | None = None) -> bool:
        if not proposal.valid or proposal.validation_error:
            raise PatchValidationError(
                proposal.validation_error or "Patch proposal is not valid"
            )
        content = new_content if new_content is not None else proposal.new_content
        if not content.strip():
            raise PatchValidationError("Refusing to apply empty content")
        # Re-validate even if caller passes content (including --yes paths)
        if looks_like_unsafe_apply(content, proposal):
            raise PatchValidationError("Refusing to apply unvalidated or prose content")

        result = write_file(
            self.workspace,
            proposal.path,
            content,
            self.approval,
            summary=f"Write changes to {proposal.path}",
            details=proposal.unified_diff[:4000],
            max_bytes=self.config.max_file_bytes,
        )
        if result.error == "Approval denied":
            return False
        if not result.ok:
            raise RuntimeError(result.error or "Write failed")
        return True

    def apply_text_file(self, path: str, content: str, summary: str) -> bool:
        from mira.services.patch_validate import looks_like_prose

        if not content.strip() or looks_like_prose(content):
            raise PatchValidationError(
                "Refusing to write empty or prose-only content"
            )
        result = write_file(
            self.workspace,
            path,
            content,
            self.approval,
            summary=summary,
            details=f"Target: {path}",
            max_bytes=self.config.max_file_bytes,
        )
        if result.error == "Approval denied":
            return False
        if not result.ok:
            raise RuntimeError(result.error or "Write failed")
        return True

    def new_session_id(self) -> str:
        return uuid.uuid4().hex[:12]


def looks_like_unsafe_apply(content: str, proposal: PatchProposal) -> bool:
    from mira.services.patch_validate import looks_like_prose

    if not proposal.valid:
        return True
    if looks_like_prose(content):
        return True
    return False


def _parse_findings(text: str) -> list[Finding]:
    match = re.search(r"```json\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    raw = match.group(1) if match else None
    if raw is None:
        match2 = re.search(r"(\[\s*\{.*\}\s*\])", text, re.DOTALL)
        raw = match2.group(1) if match2 else "[]"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    findings: list[Finding] = []
    if not isinstance(data, list):
        return []
    for item in data:
        if not isinstance(item, dict):
            continue
        sev_raw = str(item.get("severity") or "info").lower()
        try:
            severity = Severity(sev_raw)
        except ValueError:
            severity = Severity.INFO
        findings.append(
            Finding(
                severity=severity,
                title=str(item.get("title") or "Finding"),
                description=str(item.get("description") or ""),
                path=item.get("path"),
                start_line=item.get("start_line"),
                end_line=item.get("end_line"),
                suggestion=item.get("suggestion"),
            )
        )
    return findings


def _extract_summary(text: str) -> str:
    parts = re.split(r"```json", text, maxsplit=1, flags=re.IGNORECASE)
    summary = parts[0].strip()
    return summary or "Review complete."


def _suggest_test_path(path: str) -> str:
    p = path.replace("\\", "/")
    if p.startswith("src/"):
        rest = p[4:]
        if rest.endswith(".py"):
            return f"tests/unit/test_{rest.split('/')[-1]}"
    if p.endswith(".py"):
        name = p.rsplit("/", 1)[-1]
        return f"tests/test_{name}"
    if p.endswith((".ts", ".tsx", ".js", ".jsx")):
        base = p.rsplit(".", 1)[0]
        return f"{base}.test.ts"
    return f"{path}.test"


async def collect_stream(stream: AsyncIterator[StreamEvent]) -> str:
    parts: list[str] = []
    async for event in stream:
        if event.type == "text":
            parts.append(event.text)
    return "".join(parts)
