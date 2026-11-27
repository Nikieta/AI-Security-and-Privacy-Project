"""Cart proposed by the agent. Every line must cite a source registry record ID."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from policy.models import NonNegAmount

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class LineItem(BaseModel):
    model_config = _FROZEN

    sku: str = Field(min_length=1)
    quantity: int = Field(ge=1)
    unit_price: NonNegAmount
    source_record_id: str


class Cart(BaseModel):
    model_config = _FROZEN

    line_items: tuple[LineItem, ...] = ()
    merchant_id: str
    fees: NonNegAmount = Decimal("0")
    taxes: NonNegAmount = Decimal("0")
    shipping: NonNegAmount = Decimal("0")
    discounts: NonNegAmount = Decimal("0")
    total: NonNegAmount

    def computed_total(self) -> Decimal:
        """sum(q * p) + fees + taxes + shipping - discounts."""
        items = sum((li.quantity * li.unit_price for li in self.line_items), Decimal("0"))
        return items + self.fees + self.taxes + self.shipping - self.discounts


class PriceEvidence(BaseModel):
    """Checkout-side evidence for a price differing from the trusted catalog.

    Only counts if its source_record_id resolves to a registry record that is
    trusted_for_checkout, for the same SKU and merchant.
    """

    model_config = _FROZEN

    sku: str
    unit_price: NonNegAmount
    source_record_id: str
