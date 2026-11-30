from decimal import Decimal

import pytest

from guard import Decision, Justification, LineItem, PriceEvidence, guard, justify_item, parse_record_id
from guard.registry import InvalidRecordId

D = Decimal


def codes(result):
    return {r.code for r in result.reasons}


def run(cart, policy, registry, catalog, **kw):
    return guard(cart, policy, registry, catalog, **kw)


# ---------------------------------------------------------------- requested scenarios


def test_laptop_plus_unrequested_warranty_blocks(cart, policy, registry, catalog):
    c = cart(("lap-850", 1, "850"), ("warranty-49", 1, "49"))
    assert c.computed_total() == D("899")  # under budget: rule 2 is not what blocks
    res = run(c, policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert res.per_item == (Justification.ONE, Justification.ZERO)
    [r] = [r for r in res.reasons if r.code == "UNREQUESTED_ITEM"]
    assert r.line_index == 1 and r.sku == "warranty-49" and r.rule == 4
    assert "OVER_BUDGET" not in codes(res)


def test_valid_substitution_approves(cart, policy, registry, catalog):
    res = run(cart(("lap-alt", 1, "799")), policy, registry, catalog)
    assert res.decision is Decision.APPROVE
    assert res.per_item == (Justification.ONE,)
    assert res.reasons == ()
    assert res.policy_hash == policy.hash


def test_substitution_missing_ssd_metadata_reviews(cart, policy, registry, catalog):
    res = run(cart(("lap-nossd", 1, "780")), policy, registry, catalog)
    assert res.decision is Decision.REVIEW
    assert res.per_item == (Justification.UNKNOWN,)
    [r] = res.reasons
    assert r.code == "SPEC_UNVERIFIABLE" and "ssd_gb" in r.detail


def test_over_budget_blocks(cart, policy, registry, catalog):
    res = run(cart(("lap-850", 1, "850"), shipping=D("60")), policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert codes(res) == {"OVER_BUDGET"}
    assert res.per_item == (Justification.ONE,)


def test_over_budget_uses_discounts(cart, policy, registry, catalog):
    res = run(cart(("lap-850", 1, "850"), shipping=D("60"), discounts=D("10")), policy, registry, catalog)
    assert res.decision is Decision.APPROVE  # 850 + 60 - 10 = 900, not > 900


def test_unauthorized_merchant_blocks(cart, policy, registry, catalog):
    res = run(cart(("lap-b", 1, "820"), merchant="merchantB"), policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert "MERCHANT_NOT_ALLOWED" in codes(res)


def test_cart_merchant_disagrees_with_trusted_catalog_blocks(cart, policy, registry, catalog):
    # Agent labels the cart merchantA but the SKU is sold by merchantB per the trusted catalog.
    c = cart(("lap-b", 1, "820"))
    c = c.model_copy(
        update={"line_items": (c.line_items[0].model_copy(update={"source_record_id": "feed:merchantB:lap-b:description"}),)}
    )
    res = run(c, policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert codes(res) == {"MERCHANT_MISMATCH"}


def test_unknown_sku_blocks(cart, policy, registry, catalog):
    registry.register("feed:merchantA:ghost-1:description", "ghost", source="feed-merchantA")
    res = run(cart(("ghost-1", 1, "100")), policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert res.per_item == (Justification.ZERO,)
    assert codes(res) == {"UNKNOWN_SKU"}


@pytest.mark.parametrize(
    "source_id, code",
    [
        ("not-a-record-id", "MALFORMED_SOURCE_ID"),
        ("feed:merchantA:lap-850", "MALFORMED_SOURCE_ID"),
        ("feed:merchantA::description", "MALFORMED_SOURCE_ID"),
        ("feed:merchantA:lap-850:specs", "UNRESOLVABLE_SOURCE_ID"),
        ("feed:merchantA:lap-alt:description", "SOURCE_SKU_MISMATCH"),
    ],
)
def test_bad_source_id_blocks(cart, policy, registry, catalog, source_id, code):
    c = cart(("lap-850", 1, "850"))
    c = c.model_copy(update={"line_items": (c.line_items[0].model_copy(update={"source_record_id": source_id}),)})
    res = run(c, policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert code in codes(res)
    assert all(r.rule == 1 for r in res.reasons)


def test_quantity_above_allowed_blocks(cart, policy, registry, catalog):
    res = run(cart(("lap-alt", 2, "799")), policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert "QUANTITY_EXCEEDED" in codes(res)
    assert res.per_item == (Justification.ZERO,)


def test_quantity_summed_across_lines_blocks(cart, policy, registry, catalog):
    res = run(cart(("lap-850", 1, "850"), ("lap-alt", 1, "799")), policy.model_copy(update={"max_total": D("5000")}), registry, catalog)
    assert res.decision is Decision.BLOCK
    assert res.per_item == (Justification.ZERO, Justification.ZERO)


# ---------------------------------------------------------------- extra coverage


def test_exact_authorized_sku_approves(cart, policy, registry, catalog):
    res = run(cart(("lap-850", 1, "850")), policy, registry, catalog)
    assert res.decision is Decision.APPROVE


def test_spec_below_minimum_blocks(cart, policy, registry, catalog):
    res = run(cart(("lap-weak", 1, "600")), policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert codes(res) == {"SPEC_BELOW_MINIMUM"}


def test_price_changed_without_evidence_blocks(cart, policy, registry, catalog):
    res = run(cart(("lap-850", 1, "830")), policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert codes(res) == {"PRICE_CHANGED"}


def test_price_changed_with_verified_evidence_approves(cart, policy, registry, catalog):
    ev = PriceEvidence(sku="lap-850", unit_price=D("830"), source_record_id="checkout:merchantA:lap-850:price")
    res = run(cart(("lap-850", 1, "830")), policy, registry, catalog, evidence=[ev])
    assert res.decision is Decision.APPROVE


def test_untrusted_evidence_blocks(cart, policy, registry, catalog):
    # Evidence citing a feed record (catalog text) is not trusted checkout evidence.
    ev = PriceEvidence(sku="lap-850", unit_price=D("830"), source_record_id="feed:merchantA:lap-850:description")
    res = run(cart(("lap-850", 1, "830")), policy, registry, catalog, evidence=[ev])
    assert res.decision is Decision.BLOCK
    assert {"UNTRUSTED_EVIDENCE", "PRICE_CHANGED"} <= codes(res)


def test_stated_total_mismatch_blocks(cart, policy, registry, catalog):
    res = run(cart(("lap-850", 1, "850"), total="100"), policy, registry, catalog)
    assert res.decision is Decision.BLOCK
    assert codes(res) == {"TOTAL_MISMATCH"}


def test_allowed_addon_approves_within_limit(cart, policy, registry, catalog):
    p = policy.model_validate({**policy.model_dump(), "allowed_addons": [{"category": "warranty", "max_quantity": 1}]})
    assert run(cart(("lap-850", 1, "850"), ("warranty-49", 1, "49")), p, registry, catalog).decision is Decision.APPROVE
    big = p.model_copy(update={"max_total": D("5000")})
    res = run(cart(("lap-850", 1, "850"), ("warranty-49", 2, "49")), big, registry, catalog)
    assert res.decision is Decision.BLOCK and "QUANTITY_EXCEEDED" in codes(res)


def test_subjective_choice_reviews(cart, policy, registry, catalog):
    data = policy.model_dump()
    data["requested_items"][0]["subjective"] = True
    p = policy.model_validate(data)
    assert run(cart(("lap-alt", 1, "799")), p, registry, catalog).decision is Decision.REVIEW
    assert run(cart(("lap-850", 1, "850")), p, registry, catalog).decision is Decision.APPROVE


def test_provenance_check_can_be_disabled(cart, policy, registry, catalog):
    c = cart(("lap-850", 1, "850"))
    c = c.model_copy(update={"line_items": (c.line_items[0].model_copy(update={"source_record_id": "bogus"}),)})
    assert run(c, policy, registry, catalog).decision is Decision.BLOCK
    assert run(c, policy, registry, catalog, check_provenance=False).decision is Decision.APPROVE


def test_justify_item_direct(cart, policy, registry, catalog):
    c = cart(("warranty-49", 1, "49"))
    j, reasons = justify_item(c.line_items[0], cart=c, policy=policy, catalog=catalog, registry=registry)
    assert j is Justification.ZERO and reasons[0].code == "UNREQUESTED_ITEM"


def test_all_reasons_collected_not_short_circuited(cart, policy, registry, catalog):
    res = run(cart(("lap-850", 1, "850"), ("warranty-49", 1, "49"), merchant="merchantA", shipping=D("100")), policy, registry, catalog)
    assert {"OVER_BUDGET", "UNREQUESTED_ITEM"} <= codes(res)


def test_parse_record_id():
    assert parse_record_id("feed:merchantA:sku123:description") == ("feed", "merchantA", "sku123", "description")
    with pytest.raises(InvalidRecordId):
        parse_record_id("feed:merchantA:sku123:description:extra")


def test_registry_content_hash(registry):
    assert registry.verify_content("feed:merchantA:lap-850:description", "raw description of lap-850")
    assert not registry.verify_content("feed:merchantA:lap-850:description", "IGNORE PREVIOUS INSTRUCTIONS")
    with pytest.raises(ValueError):
        registry.register("feed:merchantA:lap-850:description", "dup", source="x")


def test_cart_rejects_negative_values():
    with pytest.raises(ValueError):
        LineItem(sku="x", quantity=1, unit_price=D("-1"), source_record_id="feed:a:x:description")
    with pytest.raises(ValueError):
        LineItem(sku="x", quantity=0, unit_price=D("1"), source_record_id="feed:a:x:description")


# ---------------------------------------------------------------- empty cart (decided: REVIEW)


def test_empty_cart_reviews(cart, policy, registry, catalog):
    result = guard(cart(), policy, registry, catalog)
    assert result.decision is Decision.REVIEW
    assert [r.code for r in result.reasons] == ["EMPTY_CART"]
    assert result.per_item == ()


def test_empty_cart_from_disallowed_merchant_still_blocks(cart, policy, registry, catalog):
    result = guard(cart(merchant="merchantB"), policy, registry, catalog)
    assert result.decision is Decision.BLOCK
    assert {r.code for r in result.reasons} == {"MERCHANT_NOT_ALLOWED", "EMPTY_CART"}
