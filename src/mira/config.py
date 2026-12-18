"""Configuration loading and persistence."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any, Literal

import tomli_w
from pydantic import BaseModel, Field, SecretStr

ProviderName = Literal["openai", "anthropic", "openrouter"]


class ProviderConfig(BaseModel):
    name: ProviderName = "openai"
    api_key: SecretStr | None = None
    base_url: str | None = None
    model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"


class MiraConfig(BaseModel):
    provider: ProviderConfig = Field(default_factory=ProviderConfig)
    max_file_bytes: int = 512_000
    max_chunks_per_query: int = 12
    context_token_budget: int = 12_000
    repo_map_token_budget: int = 2_000


def mira_home() -> Path:
    override = os.environ.get("MIRA_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".mira"


def config_path() -> Path:
    return mira_home() / "config.toml"


def cache_dir_for(workspace_root: Path) -> Path:
    """Stable per-repo cache directory under ~/.mira/cache/."""
    import hashlib

    digest = hashlib.sha256(str(workspace_root.resolve()).encode()).hexdigest()[:16]
    return mira_home() / "cache" / digest


def load_config() -> MiraConfig:
    path = config_path()
    data: dict[str, Any] = {}
    if path.exists():
        with path.open("rb") as fh:
            data = tomllib.load(fh)

    # Environment overrides for secrets
    env_key = (
        os.environ.get("MIRA_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("OPENROUTER_API_KEY")
    )
    provider_data = dict(data.get("provider") or {})
    if env_key and not provider_data.get("api_key"):
        provider_data["api_key"] = env_key
    if os.environ.get("MIRA_PROVIDER"):
        provider_data["name"] = os.environ["MIRA_PROVIDER"]
    if os.environ.get("MIRA_MODEL"):
        provider_data["model"] = os.environ["MIRA_MODEL"]
    data["provider"] = provider_data
    return MiraConfig.model_validate(data)


def save_config(config: MiraConfig) -> Path:
    home = mira_home()
    home.mkdir(parents=True, exist_ok=True)
    path = config_path()
    payload: dict[str, Any] = {
        "provider": {
            "name": config.provider.name,
            "model": config.provider.model,
            "embedding_model": config.provider.embedding_model,
        }
    }
    if config.provider.base_url:
        payload["provider"]["base_url"] = config.provider.base_url
    if config.provider.api_key is not None:
        payload["provider"]["api_key"] = config.provider.api_key.get_secret_value()
    payload["max_file_bytes"] = config.max_file_bytes
    payload["max_chunks_per_query"] = config.max_chunks_per_query
    payload["context_token_budget"] = config.context_token_budget
    payload["repo_map_token_budget"] = config.repo_map_token_budget
    with path.open("wb") as fh:
        tomli_w.dump(payload, fh)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


def resolve_api_key(config: MiraConfig) -> str:
    if config.provider.api_key is not None:
        value = config.provider.api_key.get_secret_value()
        if value:
            return value
    raise RuntimeError(
        "No API key configured. Run `mira init` or set MIRA_API_KEY / "
        "OPENAI_API_KEY / ANTHROPIC_API_KEY."
    )
