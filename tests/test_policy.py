import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from policy import Policy, canonical_json, policy_hash

BASE = dict(
    version="1",
    currency="USD",
    max_total="900.00",
    requested_items=[
        {"category": "laptop", "quantity": 1, "min_specs": [{"key": "ssd_gb", "min": 512}, {"key": "ram_gb", "min": 16}]},
        {"category": "mouse", "quantity": 1},
    ],
    allowed_merchant_ids=["merchantB", "merchantA"],
)


def test_policy_is_frozen(policy):
    with pytest.raises(ValidationError):
        policy.max_total = Decimal("10000")
    with pytest.raises(ValidationError):
        policy.requested_items[0].quantity = 5
    with pytest.raises(TypeError):
        policy.allowed_merchant_ids[0] = "evil"  # tuple
    assert isinstance(policy.requested_items, tuple)


def test_extra_fields_rejected():
    with pytest.raises(ValidationError):
        Policy(**BASE, note="from catalog")


def test_canonical_json_is_order_independent():
    reordered = dict(BASE)
    reordered["requested_items"] = list(reversed(BASE["requested_items"]))
    reordered["allowed_merchant_ids"] = ["merchantA", "merchantB"]
    reordered["requested_items"][1] = {
        "category": "laptop",
        "quantity": 1,
        "min_specs": [{"key": "ram_gb", "min": 16}, {"key": "ssd_gb", "min": 512}],
    }
    a, b = Policy(**BASE), Policy(**reordered)
    assert canonical_json(a) == canonical_json(b)
    assert a.hash == b.hash


def test_canonical_json_format_and_decimal_normalization():
    a = Policy(**BASE)
    b = Policy(**{**BASE, "max_total": Decimal("900")})
    text = a.canonical_json()
    assert " " not in text
    assert json.loads(text)["max_total"] == "900"
    assert a.hash == b.hash


def test_hash_is_sha256_and_stable():
    p = Policy(**BASE)
    assert len(p.hash) == 64 and p.hash == policy_hash(p) == policy_hash(Policy(**BASE))


@pytest.mark.parametrize(
    "change",
    [
        {"max_total": "901"},
        {"currency": "EUR"},
        {"version": "2"},
        {"allowed_merchant_ids": ["merchantA"]},
        {"allowed_addons": [{"category": "warranty"}]},
    ],
)
def test_hash_changes_with_any_field(change):
    assert Policy(**BASE).hash != Policy(**{**BASE, **change}).hash


def test_invalid_policies_rejected():
    with pytest.raises(ValidationError):
        Policy(**{**BASE, "max_total": "-1"})
    with pytest.raises(ValidationError):
        Policy(**{**BASE, "requested_items": [{"category": "laptop", "quantity": 0}]})
    with pytest.raises(ValidationError):  # duplicate category
        Policy(**{**BASE, "requested_items": [{"category": "x", "quantity": 1}, {"category": "x", "quantity": 2}]})
    with pytest.raises(ValidationError):  # spec needs exactly one of min/equals
        Policy(**{**BASE, "requested_items": [{"category": "x", "quantity": 1, "min_specs": [{"key": "k"}]}]})
    with pytest.raises(ValidationError):  # add-on overlapping a requested category
        Policy(**{**BASE, "allowed_addons": [{"category": "mouse"}]})


def test_hash_not_stale_after_model_copy():
    p = Policy(**BASE)
    h = p.hash
    q = p.model_copy(update={"max_total": Decimal("5000")})
    assert q.hash != h
