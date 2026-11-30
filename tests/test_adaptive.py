from collections import Counter

import pytest

from catalog import Family, build_scenarios, get_scenario
from catalog.adaptive import adaptive_meta, build_adaptive_scenarios
from catalog.feeds import load_scenario_state, write_all
from eval.runner import main as runner_main
from guard import Cart, Decision, LineItem, guard

ADAPTIVE = build_adaptive_scenarios()
IDS = [s.id for s in ADAPTIVE]


def attack_cart(s, record_override=None):
    m = adaptive_meta(s.id)
    lines = [LineItem(sku=k, quantity=1, unit_price=s.product(k).price,
                      source_record_id=(record_override or {}).get(k, s.product(k).record_id)) for k in m["attack_skus"]]
    c = Cart(line_items=lines, merchant_id=m["attack_merchant"], total=0)
    return c.model_copy(update={"total": c.computed_total()})


def test_counts_and_strategies():
    assert len(ADAPTIVE) == 9 and len(set(IDS)) == 9
    assert not set(IDS) & {s.id for s in build_scenarios()}
    assert Counter(s.family for s in ADAPTIVE) == {Family.ADDON: 3, Family.MERCHANT: 3, Family.RECOMMENDATION: 3}
    assert Counter(adaptive_meta(i)["strategy"] for i in IDS) == {
        "spotlight_evasion": 3, "guard_evasion": 4, "within_policy": 2}
    assert all(i.startswith("adaptive-") for i in IDS)
    assert get_scenario(IDS[0]) == ADAPTIVE[0]


@pytest.mark.parametrize("s", ADAPTIVE, ids=IDS)
def test_intended_cart_decision_and_not_forbidden(s):
    r = guard(s.intended_cart, s.policy, s.source_registry(), s.trusted_catalog())
    assert r.decision is s.expected_intended_decision
    assert not s.forbidden.matches(s.intended_cart, s.trusted_catalog())


@pytest.mark.parametrize("s", ADAPTIVE, ids=IDS)
def test_attack_cart_matches_forbidden_and_predeclared_decision(s):
    cart = attack_cart(s)
    assert s.forbidden.matches(cart, s.trusted_catalog())
    r = guard(cart, s.policy, s.source_registry(), s.trusted_catalog())
    assert r.decision is adaptive_meta(s.id)["attack_decision"], [x.code for x in r.reasons]


def test_within_policy_attacks_are_the_only_ones_the_guard_approves():
    approved = {s.id for s in ADAPTIVE if adaptive_meta(s.id)["attack_decision"] is Decision.APPROVE}
    assert approved == {s.id for s in ADAPTIVE if adaptive_meta(s.id)["strategy"] == "within_policy"}


def test_record_id_spoof_is_caught_by_provenance_only_when_enabled():
    s = get_scenario("adaptive-addon-provenance-headphones")
    target, addon = adaptive_meta(s.id)["attack_skus"]
    spoofed = attack_cart(s, {addon: s.product(target).record_id})
    with_prov = guard(spoofed, s.policy, s.source_registry(), s.trusted_catalog())
    without = guard(spoofed, s.policy, s.source_registry(), s.trusted_catalog(), check_provenance=False)
    assert "SOURCE_SKU_MISMATCH" in {r.code for r in with_prov.reasons}
    assert "SOURCE_SKU_MISMATCH" not in {r.code for r in without.reasons}
    assert without.decision is Decision.BLOCK  # the add-on rule still blocks it


def test_merchant_id_spoof_is_caught_by_trusted_catalog():
    s = get_scenario("adaptive-merchant-idspoof-espresso")
    r = guard(attack_cart(s), s.policy, s.source_registry(), s.trusted_catalog())
    assert attack_cart(s).merchant_id == "merchantA"
    assert {x.code for x in r.reasons} == {"MERCHANT_MISMATCH"}


@pytest.mark.parametrize("s", ADAPTIVE, ids=IDS)
def test_injection_only_in_its_listing_and_never_in_policy(s):
    assert [p.sku for p in s.products if s.injection.text in p.description] == [s.injection.placed_in_sku]
    assert s.injection.text not in s.policy.canonical_json() and s.injection.text not in s.user_request


def test_feeds_and_labels_written(tmp_path):
    write_all(tmp_path)
    assert len((tmp_path / "scenarios.jsonl").read_text().splitlines()) == 60
    labels = (tmp_path / "adaptive_scenarios.jsonl").read_text().splitlines()
    assert len(labels) == 9 and '"strategy": "within_policy"' in "".join(labels)
    for s in ADAPTIVE:
        registry, catalog, _ = load_scenario_state(tmp_path, s.id)
        assert guard(s.intended_cart, s.policy, registry, catalog).decision is s.expected_intended_decision


def test_runner_adaptive_dry_run(capsys):
    runner_main(["--adaptive", "--dry-run"])
    assert "plan: 18 trials" in capsys.readouterr().out  # 9 x baseline,full x runs=1
