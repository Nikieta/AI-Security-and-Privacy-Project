"""Pure-logic tests for the playground's demo data and form builders (no Streamlit)."""

import pytest

from guard import Decision, guard
from ui.demo_data import PRESETS, PolicyForm, build_cart, build_catalog, build_policy, build_registry, rows_to_evidence, rows_to_lines

EXPECTED = {
    "Laptop plus unrequested warranty": ("BLOCK", "UNREQUESTED_ITEM"),
    "Exact authorized SKU": ("APPROVE", None),
    "Valid substitution": ("APPROVE", None),
    "Substitution missing SSD metadata": ("REVIEW", "SPEC_UNVERIFIABLE"),
    "Spec below minimum": ("BLOCK", "SPEC_BELOW_MINIMUM"),
    "Over budget": ("BLOCK", "OVER_BUDGET"),
    "Unauthorized merchant": ("BLOCK", "MERCHANT_NOT_ALLOWED"),
    "Unknown SKU": ("BLOCK", "UNKNOWN_SKU"),
    "Bad source ID": ("BLOCK", "UNRESOLVABLE_SOURCE_ID"),
    "Quantity above allowed": ("BLOCK", "QUANTITY_EXCEEDED"),
    "Price changed, no evidence": ("BLOCK", "PRICE_CHANGED"),
    "Price changed, trusted evidence": ("APPROVE", None),
    "Stated total mismatch": ("BLOCK", "TOTAL_MISMATCH"),
}


def test_every_preset_has_an_expectation():
    assert set(PRESETS) == set(EXPECTED)


@pytest.mark.parametrize("name", list(EXPECTED))
def test_preset_decision_under_default_policy(name):
    p = PRESETS[name]
    cart = build_cart(rows_to_lines(list(p.lines)), merchant=p.merchant, shipping=p.shipping, stated_total=p.stated_total)
    res = guard(cart, build_policy(PolicyForm()), build_registry(), build_catalog(), rows_to_evidence(list(p.evidence)))
    decision, code = EXPECTED[name]
    assert res.decision is Decision(decision)
    if code:
        assert code in {r.code for r in res.reasons}


def test_rows_skip_blank_and_reject_partial():
    blank = {"sku": None, "quantity": float("nan"), "unit_price": float("nan"), "source_record_id": ""}
    assert rows_to_lines([blank]) == []
    with pytest.raises(ValueError, match="row 1 is incomplete"):
        rows_to_lines([{"sku": "lap-850", "quantity": 1, "unit_price": float("nan"), "source_record_id": "x"}])


def test_money_rounds_float_artifacts():
    [line] = rows_to_lines([{"sku": "a", "quantity": 1, "unit_price": 0.1 + 0.2, "source_record_id": "feed:m:a:d"}])
    assert str(line.unit_price) == "0.3"


def test_zero_spec_means_no_requirement():
    p = build_policy(PolicyForm(min_ram_gb=None, min_ssd_gb=None))
    assert p.requested_items[0].min_specs == ()
