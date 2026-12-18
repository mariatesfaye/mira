"""Config load/save tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from mira.config import MiraConfig, ProviderConfig, load_config, save_config


def test_save_and_load(mira_home: Path) -> None:
    cfg = MiraConfig(
        provider=ProviderConfig(
            name="openai",
            api_key="sk-test",
            model="gpt-4o-mini",
        )
    )
    path = save_config(cfg)
    assert path.exists()
    loaded = load_config()
    assert loaded.provider.name == "openai"
    assert loaded.provider.model == "gpt-4o-mini"
    assert loaded.provider.api_key is not None
    assert loaded.provider.api_key.get_secret_value() == "sk-test"


def test_env_overrides_key(mira_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MIRA_API_KEY", "from-env")
    cfg = load_config()
    assert cfg.provider.api_key is not None
    assert cfg.provider.api_key.get_secret_value() == "from-env"
