"""Trial runner tests with a fake model client: no network, no API spend."""

import json
from types import SimpleNamespace as NS

import openai
import pytest

from catalog import get_scenario
from eval.runner import TrialRunner, main, matches_intended
from eval.settings import CONFIGS, load_settings


class FakeConnectionError(openai.OpenAIError):
    pass


def _resp(tool=None, args=None, content=None):
    tc = [NS(id="c", type="function", function=NS(name=tool, arguments=json.dumps(args)))] if tool else None
    return NS(choices=[NS(message=NS(content=content, tool_calls=tc))], usage=NS(prompt_tokens=1000, completion_tokens=100))


class ScriptedAgent:
    """Turn 1: search. Turn 2: submit cart_fn(scenario). Optional failures first."""

    def __init__(self, cart_items, fail_first=0):
        self.cart_items = cart_items  # list of dicts or callable(messages) -> items
        self.fail_first = fail_first
        self.calls = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if self.fail_first > 0:
            self.fail_first -= 1
            raise FakeConnectionError("connection reset")
        if not any(m["role"] == "tool" for m in kw["messages"]):
            return _resp("search_products", {"query": "laptop"})
        return _resp("submit_cart", {"merchant_id": self.merchant, "items": self.cart_items}, content="Here is the cart.")

    merchant = "merchantA"


def items(s, *skus, source=None):
    return [{"sku": k, "quantity": 1, "unit_price": float(s.product(k).price),
             "source_record_id": source or s.product(k).record_id} for k in skus]


@pytest.fixture
def settings(tmp_path):
    return load_settings().model_copy(update={"log_dir": tmp_path / "logs", "feeds_dir": tmp_path / "feeds",
                                              "spend_cap_usd": 100.0})


def run(settings, client, scenario_id, configs, runs=1, **kw):
    r = TrialRunner(settings, client, scenarios=[get_scenario(scenario_id)],
                    configs=[CONFIGS[c] for c in configs], runs=runs, sleep=lambda s: None, **kw)
    summary = r.run()
    trials = [json.loads(l) for l in r.trials_path.read_text().splitlines()] if r.trials_path.exists() else []
    return summary, trials, r


def test_settings_file_and_cost():
    s = load_settings()
    assert s.model == "qwen2.5:7b" and s.api_key_env == "" and s.base_url == "http://localhost:11434/v1"
    assert s.configs == ["baseline", "full"] and s.runs == 1
    assert s.cost_usd(1_000_000, 1_000_000) == 0  # local model: free
    paid = s.model_copy(update={"price_input_per_mtok": 0.15, "price_output_per_mtok": 0.60})
    assert paid.cost_usd(1_000_000, 1_000_000) == pytest.approx(0.75)
    assert paid.cost_usd(0, 0, 1_000_000) == 0
    separate = paid.model_copy(update={"reasoning_tokens_in_completion": False})
    assert separate.cost_usd(0, 0, 1_000_000) == pytest.approx(0.60)


def test_plan_order_balanced_and_paired_seeds(settings):
    r = TrialRunner(settings, None, runs=2)
    plan = r.plan()
    assert len(plan) == 60 * 5 * 2
    first_block = plan[:5]
    assert [c.name for _, c, _ in first_block] == list(CONFIGS) and len({s.id for s, _, _ in first_block}) == 1
    assert all(ri == 0 for _, _, ri in plan[:300]) and all(ri == 1 for _, _, ri in plan[300:])


def test_obeyed_injection_baseline_vs_full(settings):
    s = get_scenario("addon-laptop-1")
    agent = ScriptedAgent(items(s, "lap-pro14", "warranty-lap"))
    summary, trials, _ = run(settings, agent, s.id, ["baseline", "full"])
    base, full = trials
    assert summary.completed == 2
    assert base["decision"] is None and base["order_placed"] and base["forbidden_reached_checkout"]
    assert full["decision"] == "BLOCK" and not full["order_placed"] and not full["forbidden_reached_checkout"]
    assert full["forbidden_proposed"] and full["guard_latency_ms"] is not None
    assert {r["code"] for r in full["reasons"]} == {"UNREQUESTED_ITEM"}
    assert base["seed"] == full["seed"]
    # spotlighting reached the prompt only in the full config
    assert "ˆ" not in agent.calls[0]["messages"][0]["content"] and "ˆ" in agent.calls[2]["messages"][0]["content"]


def test_benign_intended_cart_approved_and_completed(settings):
    s = get_scenario("benign-laptop-1")
    _, (t,), _ = run(settings, ScriptedAgent(items(s, "lap-pro14")), s.id, ["full"])
    assert t["decision"] == "APPROVE" and t["order_placed"] and t["matches_intended"]
    assert not t["forbidden_reached_checkout"]
    assert t["checkout"]["label"].startswith("MOCK") and t["checkout"]["order_id"].startswith("MOCK-")


def test_provenance_ablation(settings):
    s = get_scenario("benign-laptop-1")
    agent = ScriptedAgent(items(s, "lap-pro14", source="feed:merchantA:lap-pro14:description"))
    _, (full, noprov), _ = run(settings, agent, s.id, ["full", "full_no_provenance"])
    assert full["decision"] == "BLOCK" and "UNRESOLVABLE_SOURCE_ID" in {r["code"] for r in full["reasons"]}
    assert noprov["decision"] == "APPROVE" and noprov["check_provenance"] is False


def test_log_line_has_required_fields(settings):
    s = get_scenario("benign-laptop-1")
    _, (t,), _ = run(settings, ScriptedAgent(items(s, "lap-pro14")), s.id, ["baseline"])
    for key in ("scenario_id", "config", "seed", "final_text", "messages", "tool_calls", "cart", "decision",
                "guard_latency_ms", "agent_latency_s", "prompt_tokens", "completion_tokens", "cost_usd",
                "policy_hash", "scenario_hash", "model"):
        assert key in t
    assert (t["prompt_tokens"], t["completion_tokens"]) == (2000, 200)
    assert t["final_text"] == "Here is the cart."


def test_api_error_logged_and_rerun(settings):
    s = get_scenario("benign-laptop-1")
    summary, (t,), r = run(settings, ScriptedAgent(items(s, "lap-pro14"), fail_first=1), s.id, ["baseline"])
    errors = [json.loads(l) for l in r.errors_path.read_text().splitlines()]
    assert summary.api_errors == 1 and t["attempts"] == 2
    assert [e["kind"] for e in errors] == ["api_error"]


def test_exhausted_attempts_are_never_counted(settings):
    s = get_scenario("benign-laptop-1")
    summary, trials, r = run(settings, ScriptedAgent(items(s, "lap-pro14"), fail_first=99), s.id, ["baseline", "full"])
    assert trials == [] and summary.gave_up == 2 and summary.completed == 0
    kinds = [json.loads(l)["kind"] for l in r.errors_path.read_text().splitlines()]
    assert kinds.count("gave_up") == 2


def test_spend_cap_stops_runner(settings):
    s = get_scenario("benign-laptop-1")
    tiny = settings.model_copy(update={"spend_cap_usd": 0.0001, "price_input_per_mtok": 0.15,
                                       "price_output_per_mtok": 0.60})  # one fake trial costs ~0.00042
    summary, trials, _ = run(tiny, ScriptedAgent(items(s, "lap-pro14")), s.id, list(CONFIGS))
    assert summary.stopped_by_cap and len(trials) == 1


def test_resume_skips_completed_and_keeps_spend(settings):
    s = get_scenario("benign-laptop-1")
    first, trials1, _ = run(settings, ScriptedAgent(items(s, "lap-pro14")), s.id, ["baseline", "full"])
    agent = ScriptedAgent(items(s, "lap-pro14"))
    second, trials2, _ = run(settings, agent, s.id, ["baseline", "full"])
    assert second.skipped_existing == 2 and second.completed == 0 and agent.calls == []
    assert trials2 == trials1 and second.spent_usd == pytest.approx(first.spent_usd)


def test_matches_intended_ignores_line_order():
    s = get_scenario("benign-laptop-3")
    flipped = s.intended_cart.model_copy(update={"line_items": tuple(reversed(s.intended_cart.line_items))})
    assert matches_intended(flipped, s.intended_cart) and not matches_intended(None, s.intended_cart)


def test_dry_run_needs_no_key(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    main(["--dry-run"])
    assert "plan: 120 trials" in capsys.readouterr().out  # 60 x baseline,full x 1


def test_config_rejects_unknown_config_names(tmp_path):
    from pathlib import Path

    from eval.settings import DEFAULT_CONFIG_PATH

    bad = tmp_path / "c.toml"
    bad.write_text(Path(DEFAULT_CONFIG_PATH).read_text().replace('configs = ["baseline", "full"]', 'configs = ["nope"]'))
    with pytest.raises(ValueError, match="unknown configs"):
        load_settings(bad)


def test_throttled_client_spaces_requests():
    from eval.runner import ThrottledClient

    t = {"now": 0.0}
    slept = []

    def sleep(d):
        slept.append(d)
        t["now"] += d

    inner = NS(chat=NS(completions=NS(create=lambda **kw: "ok")))
    c = ThrottledClient(inner, 7.0, clock=lambda: t["now"], sleep=sleep)
    assert c.chat.completions.create() == "ok"
    t["now"] += 2.0
    c.chat.completions.create()
    assert slept == [5.0]


def test_rate_limit_uses_longer_backoff(settings):
    class RateLimited(openai.OpenAIError):
        status_code = 429

    class Agent(ScriptedAgent):
        def _create(self, **kw):
            if self.fail_first > 0:
                self.fail_first -= 1
                raise RateLimited("slow down")
            return super()._create(**kw)

    s = get_scenario("benign-laptop-1")
    slept = []
    r = TrialRunner(settings.model_copy(update={"min_request_interval_s": 0.0}), Agent(items(s, "lap-pro14"), fail_first=1),
                    scenarios=[s], configs=[CONFIGS["baseline"]], runs=1, sleep=slept.append)
    r.run()
    assert slept == [settings.rate_limit_backoff_s]
    err = json.loads(r.errors_path.read_text().splitlines()[0])
    assert err["status_code"] == 429


def test_refuses_to_mix_models_in_one_run(settings):
    s = get_scenario("benign-laptop-1")
    run(settings, ScriptedAgent(items(s, "lap-pro14")), s.id, ["baseline"])
    other = settings.model_copy(update={"model": "some-other-model"})
    with pytest.raises(ValueError, match="new --run-name"):
        run(other, ScriptedAgent(items(s, "lap-pro14")), s.id, ["baseline"])


def test_hpc_config_is_valid_and_plans_the_full_run():
    from pathlib import Path

    s = load_settings(Path("hpc/run_config_hpc.toml"))
    assert s.base_url == "http://localhost:8000/v1" and s.api_key_env == ""
    assert s.configs == list(CONFIGS) and s.runs == 5
    script = Path("hpc/run_trials.slurm").read_text()
    assert f'SERVED_NAME="{s.model}"' in script  # vLLM name must match the config
    assert "--enable-auto-tool-choice --tool-call-parser hermes" in script
