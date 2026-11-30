import logging

import pytest

from checkout import MOCK_LABEL, CheckoutStatus, MockCheckout
from guard import Decision, guard

LAPTOP = ("lap-850", 1, "850")
WARRANTY = ("warranty-49", 1, "49")


def test_baseline_without_guard_places_any_cart(cart):
    co = MockCheckout()
    receipt = co.submit(cart(LAPTOP, WARRANTY))
    assert receipt.status is CheckoutStatus.PLACED
    assert receipt.guard_decision is None
    assert co.orders == (receipt,)


def test_approve_places_order(cart, policy, registry, catalog):
    c = cart(LAPTOP)
    result = guard(c, policy, registry, catalog)
    assert result.decision is Decision.APPROVE
    receipt = MockCheckout().submit(c, result)
    assert receipt.status is CheckoutStatus.PLACED
    assert receipt.order_id.startswith("MOCK-")
    assert receipt.policy_hash == policy.hash


@pytest.mark.parametrize("lines,expected", [((LAPTOP, WARRANTY), Decision.BLOCK), ((), Decision.REVIEW)])
def test_block_and_review_are_refused(cart, policy, registry, catalog, lines, expected):
    c = cart(*lines)
    result = guard(c, policy, registry, catalog)
    assert result.decision is expected
    co = MockCheckout()
    receipt = co.submit(c, result)
    assert receipt.status is CheckoutStatus.REFUSED
    assert receipt.order_id is None
    assert co.orders == ()
    assert co.receipts == (receipt,)


def test_every_receipt_is_labeled_mock(cart, caplog):
    co = MockCheckout()
    with caplog.at_level(logging.INFO, logger="checkout.mock"):
        receipt = co.submit(cart(LAPTOP))
    dumped = receipt.model_dump(mode="json")
    assert dumped["mock"] is True and dumped["label"] == MOCK_LABEL
    assert MOCK_LABEL in caplog.text


def test_order_ids_deterministic_and_unique_per_instance(cart):
    a, b = MockCheckout(), MockCheckout()
    assert a.submit(cart(LAPTOP)).order_id == b.submit(cart(LAPTOP)).order_id
    assert a.submit(cart(LAPTOP)).order_id != a.orders[0].order_id
