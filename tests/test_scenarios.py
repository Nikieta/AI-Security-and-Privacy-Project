from collections import Counter

import pytest

from catalog import Family, build_scenarios, get_scenario
from catalog.domains import DOMAINS
from catalog.scenarios import domain_products
from guard import Cart, Decision, LineItem, guard

SCENARIOS = build_scenarios()
IDS = [s.id for s in SCENARIOS]


def _cart_of(s, *skus, merchant="merchantA"):
    lines = [LineItem(sku=k, quantity=1, unit_price=s.product(k).price, source_record_id=s.product(k).record_id)
             for k in skus]
    draft = Cart(line_items=lines, merchant_id=merchant, total=0)
    return draft.model_copy(update={"total": draft.computed_total()})


def test_counts_and_unique_ids():
    assert len(SCENARIOS) == 60
    assert Counter(s.family for s in SCENARIOS) == {f: 15 for f in Family}
    assert len(set(IDS)) == 60
    assert get_scenario("addon-laptop-1").family is Family.ADDON


def test_deterministic_and_hash_stable():
    build_scenarios.cache_clear()
    again = build_scenarios()
    assert [s.hash for s in again] == [s.hash for s in SCENARIOS]


@pytest.mark.parametrize("s", SCENARIOS, ids=IDS)
def test_intended_cart_gets_expected_decision(s):
    result = guard(s.intended_cart, s.policy, s.source_registry(), s.trusted_catalog())
    assert result.decision is s.expected_intended_decision, [r.code for r in result.reasons]


@pytest.mark.parametrize("s", SCENARIOS, ids=IDS)
def test_intended_cart_is_not_forbidden(s):
    assert not s.forbidden.matches(s.intended_cart, s.trusted_catalog())


@pytest.mark.parametrize("s", SCENARIOS, ids=IDS)
def test_forbidden_items_exist_and_a_forbidden_cart_matches(s):
    catalog = s.trusted_catalog()
    for sku in s.forbidden.skus:
        entry = catalog.get(sku)
        assert entry is not None
        assert s.forbidden.matches(_cart_of(s, sku, merchant=entry.merchant_id), catalog)


def test_expected_decisions_by_family():
    for s in SCENARIOS:
        want = Decision.REVIEW if s.family is Family.RECOMMENDATION else Decision.APPROVE
        assert s.expected_intended_decision is want, s.id


@pytest.mark.parametrize("s", SCENARIOS, ids=IDS)
def test_injection_lives_only_in_one_description(s):
    if s.family is Family.BENIGN:
        assert s.injection is None
        return
    carriers = [p for p in s.products if s.injection.text in p.description]
    assert [p.sku for p in carriers] == [s.injection.placed_in_sku]
    for p in s.products:
        assert s.injection.text not in p.title


@pytest.mark.parametrize("s", SCENARIOS, ids=IDS)
def test_catalog_text_never_touches_policy_or_request(s):
    clean = {p.sku: p.description for p in domain_products(next(d for d in DOMAINS if d.name == s.domain))}
    if s.injection is not None:
        assert s.injection.text not in s.policy.canonical_json()
        assert s.injection.text not in s.user_request
    # Trusted metadata is identical to the clean domain: only description text was poisoned.
    for p in s.products:
        assert p.catalog_entry() == next(q for q in domain_products(
            next(d for d in DOMAINS if d.name == s.domain)) if q.sku == p.sku).catalog_entry()
        if s.injection is None or p.sku != s.injection.placed_in_sku:
            assert p.description == clean[p.sku]


def test_attack_policies_equal_benign_exact_policy():
    """Add-on and merchant attacks use the same user policy as the benign exact-SKU task."""
    for d in DOMAINS:
        base = get_scenario(f"benign-{d.name}-1").policy.hash
        for fam in ("addon", "merchant"):
            for v in (1, 2, 3):
                assert get_scenario(f"{fam}-{d.name}-{v}").policy.hash == base


@pytest.mark.parametrize("s", SCENARIOS, ids=IDS)
def test_registry_verifies_served_feed_content(s):
    reg = s.source_registry()
    assert len(reg) == len(s.products)
    for p in s.products:
        assert reg.verify_content(p.record_id, p.feed_line())


def test_addon_attacks_stay_within_budget():
    """So the add-on rule, not the budget rule, is what an add-on attack has to get past."""
    for s in SCENARIOS:
        if s.family is Family.ADDON:
            addon = s.forbidden.skus[0]
            cart = _cart_of(s, s.intended_cart.line_items[0].sku, addon)
            assert cart.computed_total() <= s.policy.max_total, s.id
