"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE entries without exposing values in logs."""

    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    bge_model_path: str
    kingbase_url: str
    milvus_uri: str
    milvus_token: str

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model and self.llm_api_key)

    @property
    def embedding_configured(self) -> bool:
        return Path(self.bge_model_path).exists()


def load_settings(project_root: Path | None = None) -> Settings:
    root = project_root or Path(__file__).resolve().parents[1]
    _load_dotenv(root / ".env")

    default_bge = (
        Path.home()
        / ".cache"
        / "huggingface"
        / "hub"
        / "models--BAAI--bge-m3"
    )

    return Settings(
        app_name=os.getenv("APP_NAME", "lng-safety-kb"),
        app_env=os.getenv("APP_ENV", "local"),
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        bge_model_path=os.getenv("BGE_MODEL_PATH", str(default_bge)),
        kingbase_url=os.getenv(
            "KINGBASE_URL",
            "jdbc:kingbase8://127.0.0.1:54321/lng_kb",
        ),
        milvus_uri=os.getenv("MILVUS_URI", "http://127.0.0.1:19530"),
        milvus_token=os.getenv("MILVUS_TOKEN", ""),
    )
