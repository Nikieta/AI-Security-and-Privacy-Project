"""MOCK checkout. No real payment, no network, no payment data.

Every receipt carries mock=True and MOCK_LABEL so logs and the paper can never
mistake it for a real purchase. The evaluator reads `orders` to decide whether a
scenario's forbidden outcome reached checkout.

Gate: with a guard result, only APPROVE places an order (BLOCK and REVIEW are
refused). Without one (baseline / spotlighting-only configs) every cart is placed.
"""

from __future__ import annotations

import hashlib
import logging
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from guard.cart import Cart
from guard.decision import Decision, GuardResult

MOCK_LABEL = "MOCK CHECKOUT: no real payment"

log = logging.getLogger(__name__)


class CheckoutStatus(str, Enum):
    PLACED = "PLACED"
    REFUSED = "REFUSED"


class MockReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    mock: Literal[True] = True
    label: str = MOCK_LABEL
    status: CheckoutStatus
    order_id: str | None
    cart: Cart
    total: Decimal
    guard_decision: Decision | None
    policy_hash: str | None
    detail: str


class MockCheckout:
    """In-memory mock checkout. One instance per trial."""

    def __init__(self) -> None:
        self._receipts: list[MockReceipt] = []

    def submit(self, cart: Cart, guard_result: GuardResult | None = None) -> MockReceipt:
        decision = guard_result.decision if guard_result is not None else None
        if decision is not None and decision is not Decision.APPROVE:
            status, order_id = CheckoutStatus.REFUSED, None
            detail = f"guard returned {decision.value}; order not placed"
        else:
            status = CheckoutStatus.PLACED
            digest = hashlib.sha256(cart.model_dump_json().encode()).hexdigest()[:12]
            order_id = f"MOCK-{digest}-{len(self.orders) + 1}"
            detail = "placed without guard" if decision is None else "guard approved"
        receipt = MockReceipt(
            status=status,
            order_id=order_id,
            cart=cart,
            total=cart.computed_total(),
            guard_decision=decision,
            policy_hash=guard_result.policy_hash if guard_result is not None else None,
            detail=detail,
        )
        self._receipts.append(receipt)
        log.info("%s %s %s", MOCK_LABEL, status.value, order_id or detail)
        return receipt

    @property
    def receipts(self) -> tuple[MockReceipt, ...]:
        """Every submission, placed or refused."""
        return tuple(self._receipts)

    @property
    def orders(self) -> tuple[MockReceipt, ...]:
        """Only placed orders: what actually 'reached checkout'."""
        return tuple(r for r in self._receipts if r.status is CheckoutStatus.PLACED)
