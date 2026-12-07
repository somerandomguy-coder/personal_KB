from pathlib import Path
from typing import Optional
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class PKBConfig(BaseSettings):
    """Global configuration for AI-Native Personal Knowledge Base."""

    model_config = SettingsConfigDict(
        env_prefix="PKB_",
        env_file=".env",
        extra="ignore",
    )

    vault_path: Path = Field(default_factory=Path.cwd)
    internal_dir: Optional[Path] = None
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    llm_provider: str = "local"
    ankiconnect_url: str = "http://127.0.0.1:8765"
    # Experimental HippoRAG graph projection; hybrid search is the default
    enable_hipporag: bool = False
    # Daily review budget in minutes (pkb_review_session); a session can go past it on request
    review_daily_minutes: float = 15.0
    # Who the vault's git history credits for tool changes (Pkb-Actor trailer), e.g. claude-code
    actor: str = "agent"
    # One git commit per tool change, when the vault is its own git repository
    git_history: bool = True

    @model_validator(mode="after")
    def _resolve_internal_dir(self) -> "PKBConfig":
        if self.internal_dir is None:
            self.internal_dir = self.vault_path / ".pkb"
        return self

