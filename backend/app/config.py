"""Runtime settings, read from environment variables (and a local .env file)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """All tunables in one place. Nothing secret is ever hard-coded."""

    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), extra="ignore")

    # LLM provider: "gemini" (default) or "openai_compat" (OpenAI / Groq / any
    # OpenAI-compatible endpoint). With no key the app runs fully offline.
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_embed_model: str = "gemini-embedding-001"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.groq.com/openai/v1"
    openai_model: str = "llama-3.3-70b-versatile"
    llm_timeout_s: float = 20.0
    llm_max_retries: int = 2
    llm_min_interval_s: float = 4.2  # free tier allows 15 requests/min per model
    force_offline: bool = False

    data_dir: Path = ROOT / "data"
    db_path: Path = ROOT / "data" / "drone.db"
    frontend_dist: Path = ROOT / "frontend" / "dist"

    replay_base_interval_s: float = 0.8  # seconds per frame at speed 1x

    @property
    def llm_enabled(self) -> bool:
        """True when a usable LLM key is configured and offline is not forced."""
        if self.force_offline:
            return False
        if self.llm_provider == "gemini":
            return bool(self.gemini_api_key)
        return bool(self.openai_api_key)


@lru_cache
def get_settings() -> Settings:
    """Cached singleton accessor."""
    return Settings()
