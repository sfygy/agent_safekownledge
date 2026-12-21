"""Validated session defaults with deployment overrides."""
import os

from pydantic import BaseModel, ConfigDict, Field

from app.configs.loader import CONFIG_DIR, read_yaml


class MemorySettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool
    window_turns: int = Field(ge=1, le=20)
    token_budget: int = Field(gt=0)
    cache_enabled: bool
    cache_ttl_seconds: int = Field(gt=0)
    cache_capacity: int = Field(gt=0)


def memory_settings(*, use_env: bool = True) -> MemorySettings:
    values = read_yaml(CONFIG_DIR / "memory.yaml")
    if use_env:
        for name in MemorySettings.model_fields:
            override = os.getenv("LNG_MEMORY_" + name.upper())
            if override and override.strip():
                values[name] = override.strip()
    return MemorySettings.model_validate(values)
