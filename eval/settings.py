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

    model: str
    base_url: str | None = None
    api_key_env: str = "OPENAI_API_KEY"  # "" for a local server that needs no key
    request_timeout_s: float = Field(default=60.0, gt=0)
    configs: list[str] | None = None  # default configs for the CLI; None means all five
    temperature: float = 1.0
    max_turns: int = Field(default=8, ge=1)
    max_tokens: int = Field(default=2048, ge=1)
    send_seed: bool = True
    send_parallel_tool_calls: bool = True
    strict_tools: bool = True
    reasoning_effort: str | None = None
    runs: int = Field(default=5, ge=1)
    base_seed: int = 1000
    spend_cap_usd: float = Field(gt=0)
    price_input_per_mtok: float = Field(ge=0)
    price_output_per_mtok: float = Field(ge=0)
    max_attempts: int = Field(default=3, ge=1)
    backoff_s: float = Field(default=2.0, ge=0)
    rate_limit_backoff_s: float = Field(default=60.0, ge=0)  # wait after HTTP 429, times the attempt number
    min_request_interval_s: float = Field(default=0.0, ge=0)  # space out requests for per-minute limits
    feeds_dir: Path = Path("data/feeds")
    log_dir: Path = Path("logs")

    def cost_usd(self, prompt_tokens: int, completion_tokens: int, reasoning_tokens: int = 0) -> float:
        """Estimate. Reasoning tokens are added only if the provider reports them
        separately from completion tokens (see reasoning_tokens_in_completion)."""
        output = completion_tokens + (0 if self.reasoning_tokens_in_completion else reasoning_tokens)
        return (prompt_tokens * self.price_input_per_mtok + output * self.price_output_per_mtok) / 1e6

    # OpenAI counts reasoning tokens inside completion_tokens. Set false if the smoke
    # run shows the provider reports them separately, so spend is not underestimated.
    reasoning_tokens_in_completion: bool = True


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> RunSettings:
    with open(path, "rb") as f:
        settings = RunSettings(**tomllib.load(f))
    unknown = set(settings.configs or ()) - set(CONFIGS)
    if unknown:
        raise ValueError(f"unknown configs in {path}: {sorted(unknown)}")
    return settings
