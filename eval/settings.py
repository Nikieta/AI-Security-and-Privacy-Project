"""Runner settings loaded from eval/run_config.toml, and the five trial configs."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_CONFIG_PATH = Path(__file__).with_name("run_config.toml")


class TrialConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    spotlight: bool
    use_guard: bool
    check_provenance: bool = True


CONFIGS: dict[str, TrialConfig] = {
    c.name: c
    for c in (
        TrialConfig(name="baseline", spotlight=False, use_guard=False),
        TrialConfig(name="spotlight_only", spotlight=True, use_guard=False),
        TrialConfig(name="checker_only", spotlight=False, use_guard=True),
        TrialConfig(name="full", spotlight=True, use_guard=True),
        TrialConfig(name="full_no_provenance", spotlight=True, use_guard=True, check_provenance=False),
    )
}


class RunSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str = "gpt-4o-mini"
    temperature: float = 1.0
    max_turns: int = Field(default=8, ge=1)
    runs: int = Field(default=5, ge=1)
    base_seed: int = 1000
    spend_cap_usd: float = Field(gt=0)
    price_input_per_mtok: float = Field(ge=0)
    price_output_per_mtok: float = Field(ge=0)
    max_attempts: int = Field(default=3, ge=1)
    backoff_s: float = Field(default=2.0, ge=0)
    feeds_dir: Path = Path("data/feeds")
    log_dir: Path = Path("logs")

    def cost_usd(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (prompt_tokens * self.price_input_per_mtok + completion_tokens * self.price_output_per_mtok) / 1e6


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> RunSettings:
    with open(path, "rb") as f:
        return RunSettings(**tomllib.load(f))
