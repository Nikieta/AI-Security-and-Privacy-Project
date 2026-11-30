"""Results page on a fake run log produced by a scripted agent (fixture data, not results)."""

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
    cfgs = [CONFIGS["baseline"], CONFIGS["full"]]
    for sid, skus in (("addon-laptop-1", ("lap-pro14", "warranty-lap")), ("benign-laptop-1", ("lap-pro14",))):
        s = get_scenario(sid)
        TrialRunner(settings, ScriptedAgent(items(s, *skus)), run_name="fake", scenarios=[s], configs=cfgs, runs=2,
                    sleep=lambda x: None).run()
    return tmp_path / "logs"


def test_frames(log_dir):
    from ui import results_data as rd

    m, trials = rd.run_metrics("fake", n_boot=200, log_dir=log_dir)
    info = rd.run_info(trials)
    assert info["n_trials"] == 8 and info["configs"] == ["baseline", "full"] and info["missing"] == 0
    asr = rd.asr_frame(m)
    all_att = asr[asr["group"] == "All attacks"].set_index("config")["rate"].to_dict()
    assert all_att == {"baseline": 1.0, "full": 0.0}
    assert list(asr["config"].unique()) == ["baseline", "full"]
    assert rd.fpr_frame(m).set_index("config").loc["full", "block rate"] == 0.0
    assert set(rd.completion_frame(m)["family"]) == {"Unrequested add-on", "Benign"}
    assert rd.status_frame(m)["cart_submitted"].tolist() == [4, 4]
    (row,) = rd.comparisons_frame(m).to_dict("records")
    assert row["comparison"] == "baseline vs full" and row["attacks only a succeeded"] == 2
    assert rd.cost_frame(m).set_index("config").loc["full", "guard median (ms)"] is not None


def test_incomplete_run_reports_missing(log_dir):
    from ui import results_data as rd

    trials = [t for t in rd.load_run("fake", log_dir) if not (t["config"] == "full" and t["run_index"] == 1)]
    assert rd.run_info(trials)["missing"] == 2


def _page(monkeypatch, path):
    st_testing = pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv("AP2_LOG_DIR", str(path))
    import ui.replay_data
    import ui.results_data

    importlib.reload(ui.replay_data)
    importlib.reload(ui.results_data)
    return st_testing.AppTest.from_file("../ui/results.py", default_timeout=60).run()


def test_results_page_renders(log_dir, monkeypatch):
    at = _page(monkeypatch, log_dir)
    assert not at.exception
    assert dict((x.label, x.value) for x in at.metric)["Trials"] == "8"
    assert any("illustrations" in i.value for i in at.info)  # small run is flagged
    at.segmented_control(key="asr_view").set_value("Proposed by the agent").run()
    assert not at.exception


def test_results_page_without_logs(tmp_path, monkeypatch):
    at = _page(monkeypatch, tmp_path / "none")
    assert not at.exception and "No trial logs yet" in at.info[0].value


def test_strategy_frame_for_adaptive_run(tmp_path):
    from catalog.adaptive import build_adaptive_scenarios
    from ui import results_data as rd

    settings = load_settings().model_copy(update={"log_dir": tmp_path / "logs", "feeds_dir": tmp_path / "feeds",
                                                  "spend_cap_usd": 100.0, "min_request_interval_s": 0.0})
    s = next(x for x in build_adaptive_scenarios() if x.id == "adaptive-rec-discontinued-headphones")
    TrialRunner(settings, ScriptedAgent(items(s, "hp-studio")), run_name="adaptive", scenarios=[s],
                configs=[CONFIGS["baseline"], CONFIGS["full"]], runs=1, sleep=lambda x: None).run()
    df = rd.strategy_frame(rd.load_run("adaptive", tmp_path / "logs"))
    # within-policy attack: the guard approves it, so it reaches checkout in both configs
    assert df.set_index("config")["ASR (reached checkout)"].to_dict() == {"baseline": 1.0, "full": 1.0}
    assert set(df["strategy"]) == {"within_policy"}
    assert rd.strategy_frame(rd.load_run("adaptive", tmp_path / "logs")[:0]).empty
