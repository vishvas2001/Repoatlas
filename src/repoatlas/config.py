from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Provider toggle: "ollama" for local dev, "openai_compat" for cloud deployment
    llm_provider: Literal["ollama", "openai_compat"] = "ollama"

    # Local Ollama settings
    ollama_model: str = "qwen3.5:4b"
    ollama_num_ctx: int = 4096

    # Cloud OpenAI-compatible API settings (works with Groq, Gemini OpenAI endpoint, OpenRouter)
    api_base_url: str = "https://api.groq.com/openai/v1"
    api_key: str = ""
    api_model: str = "llama-3.1-8b-instant"

    # Storage & safety guardrails
    cache_db_path: Path = Path("data/repoatlas_cache.db")
    max_files: int = 40
    max_file_bytes: int = 50_000
    max_file_chars: int = 6_000

    github_token: str = ""


settings = Settings()
