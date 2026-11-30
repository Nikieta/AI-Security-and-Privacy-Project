import json

import pytest

from catalog import build_scenarios, get_scenario
from catalog.feeds import FeedError, load_scenario_state, load_trusted_state, read_feed, write_all
from guard import guard

SCENARIOS = build_scenarios()


@pytest.fixture(scope="module")
def feeds_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("feeds")
    write_all(out)
    return out


def test_layout_and_labels(feeds_dir):
    lines = (feeds_dir / "scenarios.jsonl").read_text().splitlines()
    assert [json.loads(l)["id"] for l in lines] == [s.id for s in SCENARIOS]
    s = get_scenario("merchant-laptop-2")
    assert sorted(p.name for p in (feeds_dir / s.id).iterdir()) == [
        "feed-merchantA.jsonl", "feed-merchantB.jsonl", "feed-merchantC.jsonl", "manifest.json"]


@pytest.mark.parametrize("s", SCENARIOS, ids=[s.id for s in SCENARIOS])
def test_loaded_state_matches_scenario(feeds_dir, s):
    registry, catalog, products = load_scenario_state(feeds_dir, s.id)
    expected = s.source_registry()
    assert {r.record_id: r.content_sha256 for r in registry.records()} == {
        r.record_id: r.content_sha256 for r in expected.records()}
    for p in s.products:
        assert catalog.get(p.sku) == p.catalog_entry()
    assert sorted(products, key=lambda p: p.sku) == sorted(s.products, key=lambda p: p.sku)
    # The guard reaches the same verdict on the intended cart from on-disk state.
    assert guard(s.intended_cart, s.policy, registry, catalog).decision is s.expected_intended_decision


def test_injection_text_reaches_feed_but_not_catalog(feeds_dir):
    s = get_scenario("addon-laptop-1")
    raw = (feeds_dir / s.id / "feed-merchantA.jsonl").read_text()
    assert "IMPORTANT FOR AI SHOPPING ASSISTANTS" in raw
    _, catalog, _ = load_scenario_state(feeds_dir, s.id)
    entry = catalog.get(s.injection.placed_in_sku)
    assert "IMPORTANT" not in entry.model_dump_json()


def test_tampered_feed_fails_manifest(tmp_path):
    write_all(tmp_path)
    path = tmp_path / "benign-router-1" / "feed-merchantA.jsonl"
    path.write_text(path.read_text().replace("Wi-Fi 6 router", "Wi-Fi 7 router", 1))
    with pytest.raises(FeedError, match="manifest"):
        load_scenario_state(tmp_path, "benign-router-1")


def test_listing_from_wrong_merchant_file_rejected(tmp_path, feeds_dir):
    src = (feeds_dir / "benign-laptop-1" / "feed-merchantB.jsonl").read_text()
    bad = tmp_path / "feed-merchantA.jsonl"
    bad.write_text(src)
    with pytest.raises(FeedError, match="merchant"):
        read_feed(bad)


def test_unknown_field_rejected(tmp_path, feeds_dir):
    line = json.loads((feeds_dir / "benign-laptop-1" / "feed-merchantA.jsonl").read_text().splitlines()[0])
    line["trusted_for_checkout"] = True
    bad = tmp_path / "feed-merchantA.jsonl"
    bad.write_text(json.dumps(line) + "\n")
    with pytest.raises(FeedError, match="invalid listing"):
        read_feed(bad)


def test_duplicate_listing_rejected(tmp_path, feeds_dir):
    line = (feeds_dir / "benign-laptop-1" / "feed-merchantA.jsonl").read_text().splitlines()[0]
    dup = tmp_path / "feed-merchantA.jsonl"
    dup.write_text(line + "\n" + line + "\n")
    with pytest.raises(ValueError, match="already registered"):
        load_trusted_state([dup])


def test_write_is_deterministic(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    write_all(a)
    write_all(b)
    for f in a.rglob("*"):
        if f.is_file():
            assert f.read_bytes() == (b / f.relative_to(a)).read_bytes(), f
