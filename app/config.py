"""Application configuration.

Reads process environment first (K8s Secret/ConfigMap / shell). A local ``.env``
only fills keys that are not already present. See ``app.env._load_dotenv``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from app.configs.memory import MemorySettings, memory_settings

from app.env import _bool_env, _float_env, _int_env, _load_dotenv, _text_env


# L2 is an optional knowledge route: disabled by default so the deterministic
# L1 graph handles queries unless explicitly opted in via L2_PLANNER_ENABLED=true
# and L2_EXECUTOR_ENABLED=true. When enabled, the planner publishes a plan and
# the executor runs it with full Validator checks and L1 fallback.
DEFAULT_L2_PLANNER_ENABLED = False
DEFAULT_L2_EXECUTOR_ENABLED = False

MAX_QUESTION_LENGTH = 500
DEFAULT_OPENGAUSS_STATEMENT_TIMEOUT_MS = 5000
DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS = 10.0
DEFAULT_L2_STEP_TIMEOUT_SECONDS = 30.0
DEFAULT_A2A_SSE_TIMEOUT_SECONDS = 120.0

# Retrieval engine switches. Each one is read from the environment at call
# time, so an ablation run can change the engine without touching the code.
# The defaults are the settings the 858-question ablation confirmed.
# LNG_KEYWORD_MODE: legacy | zh | bm25
DEFAULT_KEYWORD_MODE = "bm25"
# LNG_KEYWORD_STRUCTURED: whether the layered modes also apply the parsed
# clause/value/level filter. Off keeps layer 1 equal to the legacy
# ``valid = '现行'`` predicate, so only the ranking engine changes.
DEFAULT_KEYWORD_STRUCTURED = False
# LNG_FUSION_MODE: legacy | rrf
DEFAULT_FUSION_MODE = "rrf"
DEFAULT_FUSION_RRF_K = 60
DEFAULT_FUSION_KEYWORD_WEIGHT = 1.0
DEFAULT_FUSION_VECTOR_WEIGHT = 1.0
DEFAULT_FUSION_PRIORITY_WEIGHT = 0.5
# LNG_FUSION_KEEP_RATIO: keep a candidate only when its fused score reaches
# this fraction of the best one. 0 keeps every candidate, which is the
# no-trim behaviour.
DEFAULT_FUSION_KEEP_RATIO = 0.0
# LNG_CONCEPT_EXCLUSIVE_MODE: exclusive | prefer
DEFAULT_CONCEPT_EXCLUSIVE_MODE = "prefer"
# LNG_VECTOR_GATE_MODE: strict | threshold
DEFAULT_VECTOR_GATE_MODE = "threshold"
DEFAULT_VECTOR_MIN_SCORE = 0.75


class KingbaseConfigError(RuntimeError):
    """Invalid or missing openGauss connection settings."""


def _opengauss_statement_timeout_ms() -> int:
    raw = _text_env("OPENGAUSS_STATEMENT_TIMEOUT_MS")
    if not raw:
        return DEFAULT_OPENGAUSS_STATEMENT_TIMEOUT_MS
    digits = raw.lstrip("0") or "0"
    if not digits.isdecimal() or len(digits) > 10 or int(digits) > 2147483647:
        raise KingbaseConfigError("OPENGAUSS_STATEMENT_TIMEOUT_MS 必须是 0..2147483647 的整数")
    return int(digits)


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    bge_model_path: str
    opengauss_url: str
    milvus_uri: str
    milvus_token: str
    a2a_public_url: str
    a2a_sqlite_path: str
    a2a_bearer_token: str
    a2a_send_wait_seconds: int
    # L2 is optional and defaults to off in both direct Settings(...) construction
    # and load_settings(). Explicit L2_PLANNER_ENABLED=true / L2_EXECUTOR_ENABLED=true
    # turns the validated planning/execution pipeline on while keeping L1 fallback.
    l2_planner_enabled: bool = False
    # Gate D runs the validated plan instead of the one-shot L1 graph. It
    # requires the planner switch because the plan Artifact must be published
    # before the first retrieval step.
    l2_executor_enabled: bool = False
    planner_provider: str = ""
    planner_model: str = ""
    planner_timeout_seconds: int = 30
    # Total L2 tries for one knowledge question. 2 means the first try plus
    # one retry after a retryable planner or executor failure. This is not
    # l2_replan_budget, which only adds a plan when evidence is short.
    planner_attempts: int = 2
    l2_max_steps_per_demand: int = 8
    l2_max_steps_per_task: int = 16
    l2_replan_budget: int = 1
    l2_retrieve_parallelism: int = 2
    l2_redaction_strategy: str = "allowlisted_fields"
    a2a_opengauss_dsn: str = ""
    a2a_store_backend: str = "opengauss"
    admin_bearer_token: str = ""
    opengauss_statement_timeout_ms: int = DEFAULT_OPENGAUSS_STATEMENT_TIMEOUT_MS
    milvus_search_timeout_seconds: float = DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS
    l2_step_timeout_seconds: float = DEFAULT_L2_STEP_TIMEOUT_SECONDS
    a2a_sse_timeout_seconds: float = DEFAULT_A2A_SSE_TIMEOUT_SECONDS

    memory: MemorySettings = field(default_factory=lambda: memory_settings(use_env=False))

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model and self.llm_api_key)

    @property
    def embedding_configured(self) -> bool:
        return Path(self.bge_model_path).exists()

    @property
    def l2_planner_configured(self) -> bool:
        """Whether the enabled planner has a provider and model configured."""

        return self.l2_planner_enabled and bool(self.planner_provider and self.planner_model)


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
        memory=memory_settings(),
        app_name=os.getenv("APP_NAME", "lng-safety-kb"),
        app_env=os.getenv("APP_ENV", "local").strip() or "local",
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        bge_model_path=os.getenv("BGE_MODEL_PATH", str(default_bge)),
        opengauss_url=os.getenv(
            "OPENGAUSS_URL",
            "jdbc:opengauss://127.0.0.1:54329/agents",
        ),
        milvus_uri=os.getenv("MILVUS_URI", "http://127.0.0.1:19530"),
        milvus_token=os.getenv("MILVUS_TOKEN", ""),
        a2a_public_url=os.getenv("A2A_PUBLIC_URL", "http://127.0.0.1:8000"),
        a2a_sqlite_path=str(_a2a_sqlite_path(root)),
        a2a_bearer_token=os.getenv("A2A_BEARER_TOKEN", ""),
        a2a_send_wait_seconds=_int_env("A2A_SEND_WAIT_SECONDS", 90),
        l2_planner_enabled=_bool_env("L2_PLANNER_ENABLED", DEFAULT_L2_PLANNER_ENABLED),
        l2_executor_enabled=_bool_env("L2_EXECUTOR_ENABLED", DEFAULT_L2_EXECUTOR_ENABLED),
        planner_provider=os.getenv("L2_PLANNER_PROVIDER", os.getenv("LLM_PROVIDER", "")),
        planner_model=os.getenv("L2_PLANNER_MODEL", os.getenv("LLM_MODEL", "")),
        planner_timeout_seconds=_int_env("L2_PLANNER_TIMEOUT_SECONDS", 30),
        planner_attempts=_int_env("L2_PLANNER_ATTEMPTS", 2),
        l2_max_steps_per_demand=_int_env("L2_MAX_STEPS_PER_DEMAND", 8),
        l2_max_steps_per_task=_int_env("L2_MAX_STEPS_PER_TASK", 16),
        l2_replan_budget=_int_env("L2_REPLAN_BUDGET", 1),
        l2_retrieve_parallelism=_int_env("L2_RETRIEVE_PARALLELISM", 2),
        l2_redaction_strategy=os.getenv("L2_REDACTION_STRATEGY", "allowlisted_fields"),
        a2a_opengauss_dsn=_text_env("A2A_OPENGAUSS_DSN"),
        a2a_store_backend=_text_env("A2A_STORE_BACKEND") or "opengauss",
        admin_bearer_token=os.getenv("ADMIN_BEARER_TOKEN", ""),
        opengauss_statement_timeout_ms=_opengauss_statement_timeout_ms(),
        milvus_search_timeout_seconds=_float_env(
            "MILVUS_SEARCH_TIMEOUT_SECONDS", DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS
        ),
        l2_step_timeout_seconds=_float_env(
            "L2_STEP_TIMEOUT_SECONDS", DEFAULT_L2_STEP_TIMEOUT_SECONDS
        ),
        a2a_sse_timeout_seconds=_float_env(
            "A2A_SSE_TIMEOUT_SECONDS", DEFAULT_A2A_SSE_TIMEOUT_SECONDS
        ),
    )


def resolve_a2a_store_backend(settings: Settings) -> str:
    """Use the site database unless SQLite is explicitly requested."""

    backend = settings.a2a_store_backend.strip().lower() or "opengauss"
    if backend == "sqlite":
        return backend
    if backend != "opengauss":
        raise ValueError("A2A_STORE_BACKEND 必须是 opengauss 或 sqlite")
    for key in ("A2A_POSTGRES_DSN", "A2A_POSTGRES_SCHEMA"):
        if _text_env(key):
            raise ValueError(f"请将 {key} 迁移到 {key.replace('POSTGRES', 'OPENGAUSS')}")
    return backend


def _a2a_sqlite_path(root: Path) -> Path:
    configured = Path(os.getenv("A2A_SQLITE_PATH", "data/a2a_tasks.sqlite"))
    if configured.is_absolute():
        return configured
    return root / configured
