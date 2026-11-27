"""AppTest UI tests for ui/playground.py."""

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = st_testing.AppTest

APP = "../ui/playground.py"


def load():
    at = AppTest.from_file(APP, default_timeout=15).run()
    assert not at.exception
    return at


def table_with(at, column):
    """Read-only dataframes don't expose keys in AppTest; find one by its columns."""
    return next(d.value for d in at.dataframe if column in d.value.columns)


def hash_badge(at):
    return next(m.value for m in at.markdown if "sha256" in m.value)


def test_default_preset_blocks_warranty():
    at = load()
    assert [e.proto.title for e in at.error] == ["BLOCK"]
    per_item = table_with(at, "justified")
    assert list(per_item["justified"]) == ["1", "0"]
    assert "UNREQUESTED_ITEM" in per_item["codes"].iloc[1]


def test_switching_presets_changes_decision():
    at = load()
    at.selectbox(key="preset").select("Valid substitution").run()
    assert not at.exception and at.success and not at.error

    at.selectbox(key="preset").select("Substitution missing SSD metadata").run()
    assert not at.exception and at.warning and not at.error

    at.selectbox(key="preset").select("Over budget").run()
    assert not at.exception and at.error
    assert at.number_input(key="shipping").value == 60.0


def test_allowing_warranty_addon_approves():
    at = load()
    at.session_state["addons"] = ["warranty"]
    at.run()
    assert not at.exception and at.success and not at.error


def test_policy_edit_changes_hash():
    at = load()
    before = hash_badge(at)
    at.number_input(key="max_total").set_value(1000.0).run()
    assert not at.exception
    assert hash_badge(at) != before


def test_disabling_provenance_unblocks_bad_source_id():
    at = load()
    at.selectbox(key="preset").select("Bad source ID").run()
    assert at.error
    at.toggle(key="check_provenance").set_value(False).run()
    assert not at.exception and at.success
