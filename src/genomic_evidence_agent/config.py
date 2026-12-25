"""Runtime settings. Paths and model names come from the environment."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# src/genomic_evidence_agent/config.py -> repository root is parents[2].
_REPO_ROOT = Path(__file__).resolve().parents[2]
# The model clients read their API key (ANTHROPIC_API_KEY or OPENAI_API_KEY) and
# LangSmith reads LANGSMITH_* from the process environment. pydantic-settings loads
# .env into Settings only, so export it here too.
load_dotenv(_REPO_ROOT / ".env")


def repo_root() -> Path:
    """Directory that contains pyproject.toml, docs/, logs/, and outputs/."""
    return _REPO_ROOT


_DEFAULT_JOINED_DATASET = (
    _REPO_ROOT.parent
    / "clinvar-pathogenicity-classifier"
    / "data"
    / "processed"
    / "clinvar_uniprot_joined.parquet"
)
_DEFAULT_SCORED_VUS = (
    _REPO_ROOT.parent
    / "clinvar-pathogenicity-classifier"
    / "data"
    / "processed"
    / "vus_inference_predictions.parquet"
)


class Settings(BaseSettings):
    """Settings read from environment variables or ``.env``: table paths, model name, and PubMed options."""
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    joined_dataset: Path = _DEFAULT_JOINED_DATASET
    scored_vus: Path = _DEFAULT_SCORED_VUS
    model: str = "openai:gpt-4.1-mini"
    # Anthropic models only. Unset effort uses the model's default.
    model_effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    model_max_tokens: int = 16000

    pubmed_mcp_enabled: bool = True
    ncbi_api_key: str | None = None
    ncbi_email: str | None = None

    # Weekly PubMed job (jobs/weekly_pubmed.py).
    reports_dir: Path = _REPO_ROOT / "outputs" / "pubmed"
    weekly_query: str = (
        '("variant of uncertain significance"[tiab] OR "variants of uncertain significance"[tiab]'
        ' OR "variant of unknown significance"[tiab] OR "variants of unknown significance"[tiab]'
        ' OR VUS[tiab]) AND (classif*[tiab] OR reclassif*[tiab] OR interpret*[tiab])'
    )
    weekly_min_days: int = 7
    weekly_max_articles: int = 200
    # Push notifications through ntfy (https://ntfy.sh). Unset topic sends nothing.
    ntfy_topic: str | None = None
    ntfy_url: str = "https://ntfy.sh"
    ntfy_token: str | None = None


@lru_cache
def get_settings() -> Settings:
    """Load the settings once and reuse them on later calls."""
    return Settings()
