"""Shared fixtures."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def sample_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "auth.py").write_text(
        '''\
"""Tiny auth module for fixtures."""

def hash_password(password: str) -> str:
    return "hashed:" + password


def verify_password(password: str, hashed: str) -> bool:
    return hash_password(password) == hashed


class AuthService:
    def login(self, user: str, password: str) -> bool:
        if not user or not password:
            return False
        return verify_password(password, hash_password(password))
''',
        encoding="utf-8",
    )
    (root / "src" / "util.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (root / ".env").write_text("SECRET=should-not-index\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    return root


@pytest.fixture
def mira_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "mira-home"
    home.mkdir()
    monkeypatch.setenv("MIRA_HOME", str(home))
    return home
