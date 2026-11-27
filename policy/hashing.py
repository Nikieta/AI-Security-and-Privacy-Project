"""Canonical JSON and sha256 hashing for immutable policy objects."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from pydantic import BaseModel


def decimal_to_str(value: Decimal) -> str:
    """Normalized, non-exponent string for a Decimal: 850.00 -> '850', 0.50 -> '0.5'."""
    if not value.is_finite():
        raise ValueError(f"non-finite decimal not allowed: {value}")
    normalized = value.normalize()
    text = format(normalized, "f")
    return "0" if text in ("-0", "") else text


def canonical_json(model: BaseModel) -> str:
    """Deterministic JSON: sorted keys, no whitespace, UTF-8, normalized decimals."""
    data = model.model_dump(mode="json")
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(text: str | bytes) -> str:
    if isinstance(text, str):
        text = text.encode("utf-8")
    return hashlib.sha256(text).hexdigest()


def policy_hash(model: BaseModel) -> str:
    """sha256 of the canonical JSON of the policy."""
    return sha256_hex(canonical_json(model))
