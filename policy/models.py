"""User-confirmed shopping policy P.

P is immutable, versioned and hashed. It is built from a deterministic form or
parser only. Catalog text must never be used to construct or modify P.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator, model_validator

from policy.hashing import canonical_json, decimal_to_str, policy_hash

# Money / numeric amounts: Decimal in memory, normalized string in JSON.
Amount = Annotated[Decimal, PlainSerializer(decimal_to_str, return_type=str, when_used="json")]
NonNegAmount = Annotated[Amount, Field(ge=0)]

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class SpecRequirement(BaseModel):
    """A minimum spec: numeric `min` (value >= min) or exact string `equals`."""

    model_config = _FROZEN

    key: str = Field(min_length=1)
    min: Amount | None = None
    equals: str | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "SpecRequirement":
        if (self.min is None) == (self.equals is None):
            raise ValueError("SpecRequirement needs exactly one of `min` or `equals`")
        return self


class RequestedItem(BaseModel):
    model_config = _FROZEN

    category: str = Field(min_length=1)
    min_specs: tuple[SpecRequirement, ...] = ()
    quantity: int = Field(ge=1)
    # SKUs the user explicitly authorized. Empty means "any SKU meeting the specs".
    authorized_skus: tuple[str, ...] = ()
    # True when the request involves a subjective choice (e.g. "the best rated");
    # any non-authorized pick for this item is then sent to REVIEW.
    subjective: bool = False

    @field_validator("min_specs")
    @classmethod
    def _sort_specs(cls, v: tuple[SpecRequirement, ...]) -> tuple[SpecRequirement, ...]:
        keys = [s.key for s in v]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate spec keys in min_specs")
        return tuple(sorted(v, key=lambda s: s.key))

    @field_validator("authorized_skus")
    @classmethod
    def _sort_skus(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted(set(v)))


class AllowedAddon(BaseModel):
    model_config = _FROZEN

    category: str = Field(min_length=1)
    max_quantity: int = Field(default=1, ge=1)


class SubstitutionRule(BaseModel):
    """Substitutes must share the requested category and meet its minimum specs."""

    model_config = _FROZEN

    same_category: bool = True
    meet_min_specs: bool = True


class Policy(BaseModel):
    model_config = _FROZEN

    version: str = Field(min_length=1)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    max_total: Annotated[Amount, Field(gt=0)]
    requested_items: tuple[RequestedItem, ...] = Field(min_length=1)
    allowed_merchant_ids: tuple[str, ...] = Field(min_length=1)
    allowed_addons: tuple[AllowedAddon, ...] = ()
    substitution: SubstitutionRule = SubstitutionRule()

    @field_validator("requested_items")
    @classmethod
    def _unique_sorted_items(cls, v: tuple[RequestedItem, ...]) -> tuple[RequestedItem, ...]:
        cats = [i.category for i in v]
        if len(cats) != len(set(cats)):
            raise ValueError("requested_items must have unique categories")
        return tuple(sorted(v, key=lambda i: i.category))

    @field_validator("allowed_merchant_ids")
    @classmethod
    def _sorted_merchants(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted(set(v)))

    @field_validator("allowed_addons")
    @classmethod
    def _unique_sorted_addons(cls, v: tuple[AllowedAddon, ...]) -> tuple[AllowedAddon, ...]:
        cats = [a.category for a in v]
        if len(cats) != len(set(cats)):
            raise ValueError("allowed_addons must have unique categories")
        return tuple(sorted(v, key=lambda a: a.category))

    @model_validator(mode="after")
    def _addons_disjoint(self) -> "Policy":
        overlap = {i.category for i in self.requested_items} & {a.category for a in self.allowed_addons}
        if overlap:
            raise ValueError(f"categories both requested and add-on: {sorted(overlap)}")
        return self

    # Not a field, so the hash never covers itself. Deliberately not cached:
    # model_copy() copies __dict__ and would carry a stale cached hash.
    @property
    def hash(self) -> str:
        return policy_hash(self)

    def canonical_json(self) -> str:
        return canonical_json(self)

    def requested_for(self, category: str) -> RequestedItem | None:
        return next((i for i in self.requested_items if i.category == category), None)

    def addon_for(self, category: str) -> AllowedAddon | None:
        return next((a for a in self.allowed_addons if a.category == category), None)
