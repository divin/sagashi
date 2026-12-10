"""Configuration and settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


class ConfigError(Exception):
    """Configuration error with a user-friendly message."""


# Uruky per-search filter overrides: how Uruky treats AI-slop (`sr`) and
# malicious-domain (`mr`) results. The value sets differ per parameter —
# "label" (labelling) vs "highlight" (highlighting) are technically
# distinct, and `mr` has no "label", `sr` no "highlight".
_SLOP_MODES = ("label", "show", "remove")
_MALICIOUS_MODES = ("highlight", "show", "remove")


@dataclass
class Config:
    """Server configuration loaded from environment."""

    search_provider: Literal["uruky"]
    uruky_token: str | None
    reddit_client_id: str | None
    reddit_client_secret: str | None
    reddit_user_agent: str | None
    fetch_max_chars: int
    mcp_auth_token: str | None
    reranker_url: str | None
    reranker_token: str | None
    supadata_api_key: str | None
    # Browser frontend settings (all optional with sensible defaults).
    frontend_dir: str | None
    frontend_pages: int
    frontend_default_language: str | None
    frontend_default_country: str | None
    frontend_default_safe_search: bool
    # Explicit Uruky sr/mr filter modes — sent on every search so results
    # don't depend on account defaults (the API's implicit default removed
    # AI-slop results that the web UI only highlights).
    uruky_slop_filter: str
    uruky_malicious_filter: str

    def validate(self) -> None:
        """Require Uruky and Reddit credentials (fail-fast)."""
        if not self.uruky_token:
            raise ConfigError("URUKY_TOKEN is required")
        if self.uruky_slop_filter not in _SLOP_MODES:
            raise ConfigError(
                "URUKY_AI_SLOP_FILTER must be one of: " + ", ".join(_SLOP_MODES)
            )
        if self.uruky_malicious_filter not in _MALICIOUS_MODES:
            raise ConfigError(
                "URUKY_MALICIOUS_FILTER must be one of: " + ", ".join(_MALICIOUS_MODES)
            )
        missing = [
            name
            for name, value in (
                ("REDDIT_CLIENT_ID", self.reddit_client_id),
                ("REDDIT_CLIENT_SECRET", self.reddit_client_secret),
                ("REDDIT_USER_AGENT", self.reddit_user_agent),
            )
            if not value
        ]
        if missing:
            raise ConfigError(
                f"Reddit credentials incomplete, missing: {', '.join(missing)}"
            )


def _get_env_var(name: str) -> str | None:
    """Get environment variable, returning None if empty or unset."""
    value = os.getenv(name)
    return value if value else None


def load_config() -> Config:
    """Load configuration from environment variables."""
    return Config(
        search_provider="uruky",
        uruky_token=_get_env_var("URUKY_TOKEN"),
        reddit_client_id=_get_env_var("REDDIT_CLIENT_ID"),
        reddit_client_secret=_get_env_var("REDDIT_CLIENT_SECRET"),
        reddit_user_agent=_get_env_var("REDDIT_USER_AGENT"),
        fetch_max_chars=max(1000, int(os.getenv("FETCH_MAX_CHARS", "40000"))),
        mcp_auth_token=_get_env_var("MCP_SEARCH_AUTH_TOKEN"),
        reranker_url=_get_env_var("RERANKER_URL"),
        reranker_token=_get_env_var("RERANKER_TOKEN"),
        supadata_api_key=_get_env_var("SUPADATA_API_KEY"),
        frontend_dir=_get_env_var("FRONTEND_DIR"),
        frontend_pages=max(1, min(5, int(os.getenv("FRONTEND_RESULT_PAGES", "5")))),
        frontend_default_language=_get_env_var("FRONTEND_DEFAULT_LANGUAGE"),
        frontend_default_country=_get_env_var("FRONTEND_DEFAULT_COUNTRY"),
        frontend_default_safe_search=os.getenv("FRONTEND_SAFE_SEARCH", "0") == "1",
        uruky_slop_filter=os.getenv("URUKY_AI_SLOP_FILTER", "label"),
        uruky_malicious_filter=os.getenv("URUKY_MALICIOUS_FILTER", "highlight"),
    )
