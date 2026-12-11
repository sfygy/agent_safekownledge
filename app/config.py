"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


# L2 is an optional knowledge route: disabled by default so the deterministic
# L1 graph handles queries unless explicitly opted in via L2_PLANNER_ENABLED=true
# and L2_EXECUTOR_ENABLED=true. When enabled, the planner publishes a plan and
# the executor runs it with full Validator checks and L1 fallback.
DEFAULT_L2_PLANNER_ENABLED = False
DEFAULT_L2_EXECUTOR_ENABLED = False

MAX_QUESTION_LENGTH = 500
DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS = 5000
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
    # Empty backend: a non-empty DSN selects PostgreSQL, otherwise SQLite.
    a2a_postgres_dsn: str = ""
    a2a_store_backend: str = ""
    admin_bearer_token: str = ""
    kingbase_statement_timeout_ms: int = DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS
    milvus_search_timeout_seconds: float = DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS
    l2_step_timeout_seconds: float = DEFAULT_L2_STEP_TIMEOUT_SECONDS
    a2a_sse_timeout_seconds: float = DEFAULT_A2A_SSE_TIMEOUT_SECONDS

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
        app_name=os.getenv("APP_NAME", "lng-safety-kb"),
        app_env=os.getenv("APP_ENV", "local").strip() or "local",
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
        a2a_postgres_dsn=_text_env("A2A_POSTGRES_DSN"),
        a2a_store_backend=_text_env("A2A_STORE_BACKEND"),
        admin_bearer_token=os.getenv("ADMIN_BEARER_TOKEN", ""),
        kingbase_statement_timeout_ms=_int_env(
            "KINGBASE_STATEMENT_TIMEOUT_MS", DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS
        ),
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
    """Return ``postgres`` or ``sqlite`` from the backend switch and DSN.

    ``postgres`` requires a non-empty DSN. ``sqlite`` keeps the SQLite file even
    when a DSN is also present. An empty switch follows the DSN.
    """

    backend = settings.a2a_store_backend.strip().lower()
    dsn = settings.a2a_postgres_dsn.strip()
    if backend == "postgres":
        if not dsn:
            raise ValueError("A2A_STORE_BACKEND=postgres 时 A2A_POSTGRES_DSN 不能为空")
        return "postgres"
    if backend == "sqlite":
        return "sqlite"
    if backend == "":
        return "postgres" if dsn else "sqlite"
    raise ValueError("A2A_STORE_BACKEND 必须是 postgres、sqlite 或留空")


def _a2a_sqlite_path(root: Path) -> Path:
    configured = Path(os.getenv("A2A_SQLITE_PATH", "data/a2a_tasks.sqlite"))
    if configured.is_absolute():
        return configured
    return root / configured


def _text_env(name: str) -> str:
    return os.getenv(name, "").strip()


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return int(raw)


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return float(raw)


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} 必须是布尔值")
