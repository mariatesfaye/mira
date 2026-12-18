"""Regression tests for audit security & reliability findings."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from mira.config import MiraConfig
from mira.domain.models import Completion, CompletionUsage, Message, StreamEvent
from mira.services.approval import AlwaysAllowGate, AlwaysDenyGate
from mira.services.diff_filter import filter_secret_diff
from mira.services.indexer import Indexer, open_index_db
from mira.services.orchestrator import Orchestrator
from mira.services.patch_validate import PatchValidationError, validate_proposed_content
from mira.tools.filesystem import ListDirTool, write_file
from mira.tools.git import git_diff, validate_git_revision
from mira.tools.grep import GrepTool
from mira.workspace import PathEscapeError, Workspace


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")
    return repo


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]


class FakeLLM:
    def __init__(self, content: str) -> None:
        self.content = content
        self.model = "fake"
        self.last_messages: list[Message] | None = None

    async def complete(self, messages: list[Message], **kwargs: object) -> Completion:
        self.last_messages = messages
        return Completion(content=self.content, model=self.model, usage=CompletionUsage())

    async def stream(self, messages: list[Message], **kwargs: object):
        self.last_messages = messages
        yield StreamEvent(type="text", text=self.content)
        yield StreamEvent(type="done")


# --- 1. Indexer symlink bypass ---


@pytest.mark.asyncio
async def test_indexer_rejects_tracked_outbound_symlink(
    tmp_path: Path, mira_home: Path
) -> None:
    repo = _init_repo(tmp_path)
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("TOP_SECRET_TOKEN=abc\n", encoding="utf-8")
    link = repo / "leak_link.py"
    link.symlink_to(outside)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "add symlink")

    ws = Workspace.discover(repo)
    # Tool path correctly blocks
    with pytest.raises(PathEscapeError):
        ws.resolve_path("leak_link.py")

    db = open_index_db(ws)
    stats = await Indexer(ws, db, FakeEmbedder()).index()
    assert db.get_file_hash("leak_link.py") is None
    assert stats.files_skipped >= 1
    # Ensure secret never landed in any chunk
    for chunk in db.all_chunks():
        assert "TOP_SECRET_TOKEN" not in chunk.text
    db.close()


# --- 2. Grep secret leakage ---


def test_grep_denies_committed_secrets(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / ".env").write_text("DATABASE_URL=postgres://secret\n", encoding="utf-8")
    (repo / "secret.pem").write_text(
        "-----BEGIN PRIVATE KEY-----\nfake\n", encoding="utf-8"
    )
    (repo / "credentials.json").write_text('{"key":"s3cr3t"}\n', encoding="utf-8")
    (repo / "id_rsa").write_text("PRIVATE RSA KEY MATERIAL\n", encoding="utf-8")
    (repo / "src" / "app.py").write_text(
        "def main():\n    return 'ok'\n", encoding="utf-8"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "secrets")

    ws = Workspace.discover(repo)
    grep = GrepTool(ws)
    for pattern, banned in [
        ("DATABASE_URL", "postgres://secret"),
        ("PRIVATE KEY", "BEGIN PRIVATE KEY"),
        ("s3cr3t", "s3cr3t"),
        ("PRIVATE RSA", "PRIVATE RSA"),
    ]:
        result = grep.run(pattern=pattern)
        assert result.ok, result.error
        assert banned not in (result.output or "")
        assert ".env" not in (result.output or "")
        assert "secret.pem" not in (result.output or "")
        assert "credentials.json" not in (result.output or "")
        assert "id_rsa" not in (result.output or "")

    # Non-secret still searchable
    ok = grep.run(pattern="def main")
    assert ok.ok
    assert "app.py" in ok.output


def test_grep_denies_direct_secret_path(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "secret.pem").write_text("-----BEGIN PRIVATE KEY-----\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "pem")
    ws = Workspace.discover(repo)
    result = GrepTool(ws).run(pattern="BEGIN", path="secret.pem")
    assert not result.ok
    assert "denied" in (result.error or "").lower()


# --- 3. Review diff secret leakage ---


def test_filter_secret_diff_redacts_env(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    ws = Workspace.discover(repo)
    diff = """\
diff --git a/.env b/.env
index 111..222 100644
--- a/.env
+++ b/.env
@@ -1 +1,2 @@
-OLD=
+DATABASE_URL=postgres://secret
+TOKEN=abc
diff --git a/src/app.py b/src/app.py
index 111..222 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,2 +1,3 @@
 def main():
+    # note
     return 1
"""
    filtered, redacted = filter_secret_diff(ws, diff)
    assert ".env" in redacted
    assert "postgres://secret" not in filtered
    assert "TOKEN=abc" not in filtered
    assert "src/app.py" in filtered
    assert "def main" in filtered


@pytest.mark.asyncio
async def test_review_prompt_excludes_staged_env(
    tmp_path: Path, mira_home: Path
) -> None:
    repo = _init_repo(tmp_path)
    (repo / ".env").write_text("DATABASE_URL=postgres://should-not-leak\n", encoding="utf-8")
    _git(repo, "add", ".env")
    # also stage a normal change
    (repo / "src" / "app.py").write_text(
        "def main():\n    return 2\n", encoding="utf-8"
    )
    _git(repo, "add", "src/app.py")

    ws = Workspace.discover(repo)
    db = open_index_db(ws)
    llm = FakeLLM(
        "Summary: ok\n\n```json\n[]\n```\n"
    )
    orch = Orchestrator(ws, MiraConfig(), llm, FakeEmbedder(), db)
    result = await orch.review(staged=True)
    assert llm.last_messages is not None
    prompt = llm.last_messages[-1].content
    assert "postgres://should-not-leak" not in prompt
    assert ".env" in (result.redacted_paths or [])
    db.close()


# --- 4. Unsafe patch application ---


def test_validate_rejects_prose_only() -> None:
    with pytest.raises(PatchValidationError):
        validate_proposed_content("Sure, done.", require_fence=True)
    with pytest.raises(PatchValidationError):
        validate_proposed_content("Here is the update you asked for.", require_fence=True)


def test_validate_accepts_fenced_code() -> None:
    v = validate_proposed_content("```python\ndef x():\n    return 1\n```", require_fence=True)
    assert "def x" in v.content


@pytest.mark.asyncio
async def test_prose_llm_cannot_overwrite_even_with_yes(
    tmp_path: Path, mira_home: Path
) -> None:
    repo = _init_repo(tmp_path)
    ws = Workspace.discover(repo)
    db = open_index_db(ws)
    target = "src/app.py"
    before = (repo / target).read_text(encoding="utf-8")

    orch = Orchestrator(
        ws,
        MiraConfig(),
        FakeLLM("Sure, I updated the file for you."),
        FakeEmbedder(),
        db,
        approval=AlwaysAllowGate(),  # --yes equivalent
    )
    proposal = await orch.propose_patch("rewrite", target)
    assert proposal.valid is False
    assert proposal.new_content == ""
    with pytest.raises(PatchValidationError):
        orch.apply_patch(proposal)
    assert (repo / target).read_text(encoding="utf-8") == before
    db.close()


# --- 5. list_dir symlink crash ---


def test_list_dir_skips_outbound_symlink(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("nope\n", encoding="utf-8")
    (repo / "link-out.txt").symlink_to(outside)
    ws = Workspace.discover(repo)
    result = ListDirTool(ws).run(path=".")
    assert result.ok, result.error
    assert "outside.txt" not in result.output
    assert "skipped" in result.output.lower() or "link-out" not in result.output


# --- 6. Write cannot bypass approval ---


def test_write_file_requires_approval(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    ws = Workspace.discover(repo)
    denied = write_file(
        ws,
        "pwned.txt",
        "owned",
        AlwaysDenyGate(),
        summary="bypass attempt",
    )
    assert not denied.ok
    assert not (repo / "pwned.txt").exists()

    allowed = write_file(
        ws,
        "ok.txt",
        "hello",
        AlwaysAllowGate(),
        summary="ok",
    )
    assert allowed.ok
    assert (repo / "ok.txt").read_text(encoding="utf-8") == "hello"


def test_write_file_safely_requires_approval_kwarg(tmp_path: Path) -> None:
    """Public API must not allow writes without an ApprovalGate argument."""
    import inspect

    from mira.tools import filesystem

    sig = inspect.signature(filesystem.write_file)
    assert "approval" in sig.parameters
    # No default that auto-allows
    assert sig.parameters["approval"].default is inspect.Parameter.empty


# --- 7. Git option injection ---


def test_git_revision_rejects_options() -> None:
    with pytest.raises(ValueError):
        validate_git_revision("--output=/tmp/pwned")
    with pytest.raises(ValueError):
        validate_git_revision("-c")
    with pytest.raises(ValueError):
        validate_git_revision("HEAD; rm -rf /")
    assert validate_git_revision("HEAD~1") == "HEAD~1"
    assert validate_git_revision("main...HEAD") == "main...HEAD"


def test_git_diff_rejects_option_base(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    ws = Workspace.discover(repo)
    result = git_diff(ws, base="--cached")
    assert not result.ok
    assert "option" in (result.error or "").lower() or "unsupported" in (
        result.error or ""
    ).lower()


# --- Grounding ---


@pytest.mark.asyncio
async def test_ask_flags_unsupported_citations(
    tmp_path: Path, mira_home: Path
) -> None:
    repo = _init_repo(tmp_path)
    ws = Workspace.discover(repo)
    db = open_index_db(ws)
    await Indexer(ws, db, FakeEmbedder()).index()
    llm = FakeLLM("See totally/fake.py:99-120 for details.")
    orch = Orchestrator(ws, MiraConfig(), llm, FakeEmbedder(), db)
    answer = await orch.ask("where is main?")
    assert "unsupported citation" in answer.lower()
    db.close()
