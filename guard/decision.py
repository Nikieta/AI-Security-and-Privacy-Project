from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict


class Justification(str, Enum):
    ZERO = "0"
    UNKNOWN = "?"
    ONE = "1"


class Decision(str, Enum):
    APPROVE = "APPROVE"
    BLOCK = "BLOCK"
    REVIEW = "REVIEW"


class Reason(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    rule: int  # CLAUDE.md guard rule number (1-5)
    line_index: int | None = None
    sku: str | None = None
    detail: str = ""


class GuardResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    decision: Decision
    reasons: tuple[Reason, ...]
    per_item: tuple[Justification, ...]
    policy_hash: str
