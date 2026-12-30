"""Import policy for the isolated v4 schema."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.configs.loader import CONFIG_DIR, read_yaml
from app.leaf_schema import LEAF_TYPES, QUESTION_TYPES


class V4Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    warn_missing_locator_block_types: list[str]
    allowed_retrieval_valid_statuses: list[str] = Field(min_length=1)
    table_max_count: int = Field(ge=0, le=20)
    table_total_char_budget: int = Field(ge=0)
    parent_max_depth: int = Field(ge=0, le=20)
    parent_total_char_budget: int = Field(ge=0)
    excluded_statuses: list[str] = Field(min_length=1)
    ignore_derived_false_for_non_active: bool
    non_citable_block_types: list[str] = Field(min_length=1)
    block_type_to_leaf_type: dict[str, str] = Field(min_length=14)
    default_level: str = Field(min_length=1, max_length=32)
    default_question_types: list[str] = Field(min_length=1)
    embed_token_warn_limit: int = Field(gt=0)
    embed_token_hard_limit: int = Field(gt=0, le=512)

    @model_validator(mode="after")
    def validate_policy(self):
        if self.embed_token_warn_limit >= self.embed_token_hard_limit:
            raise ValueError("token warning must precede hard limit")
        if not set(self.block_type_to_leaf_type.values()) <= LEAF_TYPES:
            raise ValueError("unsupported leaf type")
        if not set(self.default_question_types) <= QUESTION_TYPES:
            raise ValueError("unsupported question type")
        if not self.default_level.strip() or any(not s.strip() for s in self.excluded_statuses):
            raise ValueError("blank level or status")
        if not set(self.allowed_retrieval_valid_statuses) <= {"现行", "待确认"}:
            raise ValueError("only non-repealed statuses may be retrieved")
        return self


def load_rules() -> V4Rules:
    return V4Rules.model_validate(read_yaml(CONFIG_DIR / "v4_ingest.yaml"))
