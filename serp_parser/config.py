"""Runtime settings, read once from environment variables (and an optional .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw and raw.strip() else default


def _str(name: str, default: str = "") -> str:
    raw = os.getenv(name)
    return raw.strip() if raw and raw.strip() else default


@dataclass(frozen=True)
class Settings:
    # Storage
    db_path: Path
    keywords_file: Path
    raw_dir: Path

    # SERP
    serp_provider: str  # serpapi | serper | mock
    serpapi_key: str
    serper_key: str
    serp_country: str = "ca"
    serp_language: str = "en"
    serp_google_domain: str = "google.ca"
    serp_location: str = "Canada"
    serp_device: str = "mobile"
    serp_depth: int = 10
    serp_fill_to_depth: bool = True

    # Page fetching
    fetch_timeout: int = 20
    fetch_concurrency: int = 6
    use_jina_fallback: bool = True
    jina_api_key: str = ""
    use_playwright_fallback: bool = False
    follow_affiliate_redirects: bool = True
    max_affiliate_links_per_page: int = 8

    # LLM
    llm_provider: str = "anthropic"  # anthropic | openai | mock
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"
    openai_api_key: str = ""
    openai_model: str = "gpt-5-mini"
    llm_max_chars: int = 12000
    relabel_after_days: int = 30

    # Google Sheets
    google_sheet_id: str = ""
    google_service_account_file: str = ""

    # Misc
    timezone: str = "America/Toronto"
    user_agent: str = field(
        default=(
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
        )
    )

    @property
    def sheets_enabled(self) -> bool:
        return bool(self.google_sheet_id and self.google_service_account_file)


def load_settings(env_file: str | os.PathLike | None = None) -> Settings:
    load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)

    serpapi_key = _str("SERPAPI_API_KEY")
    serper_key = _str("SERPER_API_KEY")
    anthropic_key = _str("ANTHROPIC_API_KEY")
    openai_key = _str("OPENAI_API_KEY")

    # "auto" picks the first provider that has a key, otherwise falls back to mock data,
    # so the project runs end-to-end on a fresh clone without any credentials.
    serp_provider = _str("SERP_PROVIDER", "auto").lower()
    if serp_provider == "auto":
        serp_provider = "serpapi" if serpapi_key else "serper" if serper_key else "mock"

    llm_provider = _str("LLM_PROVIDER", "auto").lower()
    if llm_provider == "auto":
        llm_provider = "anthropic" if anthropic_key else "openai" if openai_key else "mock"

    def path(name: str, default: str) -> Path:
        p = Path(_str(name, default))
        return p if p.is_absolute() else PROJECT_ROOT / p

    return Settings(
        db_path=path("DB_PATH", "data/serp.db"),
        keywords_file=path("KEYWORDS_FILE", "config/keywords.csv"),
        raw_dir=path("RAW_DIR", "data/raw"),
        serp_provider=serp_provider,
        serpapi_key=serpapi_key,
        serper_key=serper_key,
        serp_country=_str("SERP_COUNTRY", "ca"),
        serp_language=_str("SERP_LANGUAGE", "en"),
        serp_google_domain=_str("SERP_GOOGLE_DOMAIN", "google.ca"),
        serp_location=_str("SERP_LOCATION", "Canada"),
        serp_device=_str("SERP_DEVICE", "mobile"),
        serp_depth=_int("SERP_DEPTH", 10),
        serp_fill_to_depth=_bool("SERP_FILL_TO_DEPTH", True),
        fetch_timeout=_int("FETCH_TIMEOUT", 20),
        fetch_concurrency=_int("FETCH_CONCURRENCY", 6),
        use_jina_fallback=_bool("USE_JINA_FALLBACK", True),
        jina_api_key=_str("JINA_API_KEY"),
        use_playwright_fallback=_bool("USE_PLAYWRIGHT_FALLBACK", False),
        follow_affiliate_redirects=_bool("FOLLOW_AFFILIATE_REDIRECTS", True),
        max_affiliate_links_per_page=_int("MAX_AFFILIATE_LINKS_PER_PAGE", 8),
        llm_provider=llm_provider,
        anthropic_api_key=anthropic_key,
        anthropic_model=_str("ANTHROPIC_MODEL", "claude-haiku-5-5"),
        openai_api_key=openai_key,
        openai_model=_str("OPENAI_MODEL", "gpt-5-mini"),
        llm_max_chars=_int("LLM_MAX_CHARS", 12000),
        relabel_after_days=_int("RELABEL_AFTER_DAYS", 30),
        google_sheet_id=_str("GOOGLE_SHEET_ID"),
        google_service_account_file=_str("GOOGLE_SERVICE_ACCOUNT_FILE"),
        timezone=_str("RUN_TIMEZONE", "America/Toronto"),
    )
