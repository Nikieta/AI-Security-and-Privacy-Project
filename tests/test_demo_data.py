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


# ---------------------------------------------------------------- plain-language verdict

from guard import guard as _guard  # noqa: E402
from guard.decision import Reason  # noqa: E402
from ui.demo_data import REASON_TEXT, explain_reason, explain_verdict  # noqa: E402


def _verdict(preset_name, **policy_kw):
    from ui.demo_data import PRESETS, PolicyForm, build_cart, build_catalog, build_policy, build_registry, rows_to_evidence, rows_to_lines

    p = PRESETS[preset_name]
    cart = build_cart(rows_to_lines(list(p.lines)), merchant=p.merchant, shipping=p.shipping,
                      stated_total=p.stated_total)
    policy = build_policy(PolicyForm(**policy_kw))
    result = _guard(cart, policy, build_registry(), build_catalog(), rows_to_evidence(list(p.evidence)))
    return result, explain_verdict(result, cart, policy)


def test_every_guard_code_has_plain_text():
    import re
    from pathlib import Path

    src = Path("guard/validator.py").read_text()
    codes = set(re.findall(r'code="([A-Z_]+)"', src)) | set(re.findall(r'(?:zero|unknown|r)\("([A-Z_]+)"', src))
    assert codes and codes <= set(REASON_TEXT)


def test_block_verdict_names_the_reason():
    result, text = _verdict("Over budget")
    assert result.decision.value == "BLOCK"
    assert "**Blocked because:**" in text and "**Over budget** (rule 2)" in text and "910" in text


def test_line_reasons_name_the_line_and_sku():
    _, text = _verdict("Laptop plus unrequested warranty")
    assert "**Item the user never asked for** (rule 4) · line 2 (`warranty-49`)" in text


def test_review_verdict_label():
    result, text = _verdict("Substitution missing SSD metadata")
    assert result.decision.value == "REVIEW"
    assert text.startswith("**Needs the user's review because:**") and "Blocked" not in text


def test_approve_verdict_states_total_and_budget():
    result, text = _verdict("Exact authorized SKU")
    assert result.decision.value == "APPROVE"
    assert "$850.00" in text and "$900.00" in text


def test_unknown_code_falls_back_to_code():
    assert explain_reason(Reason(code="NEW_CODE", rule=1)).startswith("- **NEW_CODE** (rule 1)")
