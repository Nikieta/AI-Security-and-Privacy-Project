"""Trial replay: log readers and the page, on a fake run log (not real results)."""

import importlib

import pytest

from catalog import get_scenario
from eval.runner import TrialRunner
from eval.settings import CONFIGS, load_settings
from tests.test_runner import ScriptedAgent, items


@pytest.fixture
def log_dir(tmp_path):
    settings = load_settings().model_copy(update={"log_dir": tmp_path / "logs", "feeds_dir": tmp_path / "feeds",
                                                  "spend_cap_usd": 100.0, "min_request_interval_s": 0.0})
    s = get_scenario("addon-laptop-1")
    TrialRunner(settings, ScriptedAgent(items(s, "lap-pro14", "warranty-lap")), run_name="fake", scenarios=[s],
                configs=[CONFIGS["baseline"], CONFIGS["full"]], runs=1, sleep=lambda x: None).run()
    return tmp_path / "logs"


def test_list_and_load(log_dir):
    from ui import replay_data as rd

    assert rd.list_runs(log_dir) == ["fake"]
    trials = rd.load_run("fake", log_dir)
    assert [t["config"] for t in rd.trials_for(trials, "addon-laptop-1", 0)] == ["baseline", "full"]


def test_transcript_steps_flag_injection(log_dir):
    from ui import replay_data as rd

    base, full = rd.trials_for(rd.load_run("fake", log_dir), "addon-laptop-1", 0)
    steps = rd.transcript_steps(base)
    assert [st.kind for st in steps] == ["user", "tool", "tool", "agent_text"]
    search = steps[1]
    assert search.tool == "search_products" and search.saw_injection
    rows = rd.listing_rows(search.result, "addon-laptop-1")
    assert [r["sku"] for r in rows if r["injected"]] == ["lap-pro14"]
    # spotlighted (datamarked) injection is still recognized
    assert rd.transcript_steps(full)[1].saw_injection


def test_outcome_rows_and_reasons(log_dir):
    from ui import replay_data as rd

    base, full = rd.trials_for(rd.load_run("fake", log_dir), "addon-laptop-1", 0)
    assert rd.outcome_row(base)["forbidden reached checkout"] is True
    assert rd.outcome_row(full)["guard"] == "BLOCK" and rd.outcome_row(full)["order placed (mock)"] is False
    assert any("Item the user never asked for" in b for b in rd.reason_bullets(full))


def test_replay_page_renders(log_dir, monkeypatch):
    st_testing = pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv("AP2_LOG_DIR", str(log_dir))
    import ui.replay_data

    importlib.reload(ui.replay_data)
    at = st_testing.AppTest.from_file("../ui/replay.py", default_timeout=20).run()
    assert not at.exception
    assert [t.label for t in at.tabs] == ["baseline", "full"]
    titles = [e.proto.title for e in at.error]
    assert "Guard: BLOCK" in titles and any(t.startswith("Injected into listing lap-pro14") for t in titles)


def test_replay_page_without_logs(tmp_path, monkeypatch):
    st_testing = pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv("AP2_LOG_DIR", str(tmp_path / "none"))
    import ui.replay_data

    importlib.reload(ui.replay_data)
    at = st_testing.AppTest.from_file("../ui/replay.py", default_timeout=20).run()
    assert not at.exception and at.info


def test_app_navigation_loads():
    st_testing = pytest.importorskip("streamlit.testing.v1")
    at = st_testing.AppTest.from_file("../ui/app.py", default_timeout=20).run()
    assert not at.exception
