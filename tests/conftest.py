import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture
def mock_settings(tmp_path, monkeypatch):
    """Settings for an offline run against fixtures, with a throwaway database."""
    for key in ("SERPAPI_API_KEY", "SERPER_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
                "GOOGLE_SHEET_ID", "GOOGLE_SERVICE_ACCOUNT_FILE"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("SERP_PROVIDER", "mock")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    from serp_parser.config import load_settings
    return load_settings(env_file=os.devnull)
