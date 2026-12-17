"""Process env beats .env; .env only fills missing keys."""

from __future__ import annotations

import os
from pathlib import Path

from app.env import _load_dotenv


def test_process_env_wins_over_dotenv(tmp_path: Path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "LLM_MODEL=from-dotenv\nOPENGAUSS_HOST=from-dotenv\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("LLM_MODEL", "from-process")
    monkeypatch.delenv("OPENGAUSS_HOST", raising=False)
    monkeypatch.setenv("OPENGAUSS_PORT", "")  # explicit empty must not be overwritten

    _load_dotenv(dotenv)

    assert os.environ["LLM_MODEL"] == "from-process"
    assert os.environ["OPENGAUSS_HOST"] == "from-dotenv"
    assert os.environ["OPENGAUSS_PORT"] == ""
