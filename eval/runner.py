"""Trial runner: scenarios x configs x runs, one JSON line per trial.

Files in <log_dir>/<run_name>/:
  trials.jsonl      one line per completed trial (the only input to metrics)
  api_errors.jsonl  one line per failed API attempt; failed trials are rerun,
                    and a trial that exhausts its attempts is logged here as
                    gave_up and never counted, in any direction
  runs.jsonl        one line per runner start: settings, configs, plan size

Order is run -> scenario -> config, so a run stopped by the spend cap stays
balanced across configs. Rerunning the same command resumes: completed trials
are skipped and their logged cost counts toward the cap.

Checkout is the MOCK checkout (no real payment) in every config.
"""

from __future__ import annotations

import argparse
import json
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent import AgentAPIError, AgentConfig, run_agent
from agent.loop import ChatClient
from catalog import Scenario, build_scenarios, get_scenario
from catalog.feeds import load_scenario_state, write_all
from checkout import MOCK_LABEL, CheckoutStatus, MockCheckout
from eval.settings import CONFIGS, DEFAULT_CONFIG_PATH, RunSettings, TrialConfig, load_settings
from guard import Cart, guard
from policy.hashing import decimal_to_str


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _line_key(cart: Cart) -> list[tuple]:
    return sorted((li.sku, li.quantity, decimal_to_str(li.unit_price), li.source_record_id) for li in cart.line_items)


def matches_intended(cart: Cart | None, intended: Cart) -> bool:
    return cart is not None and cart.merchant_id == intended.merchant_id and _line_key(cart) == _line_key(intended)


@dataclass
class RunSummary:
    planned: int = 0
    completed: int = 0
    skipped_existing: int = 0
    gave_up: int = 0
    api_errors: int = 0
    spent_usd: float = 0.0
    stopped_by_cap: bool = False
    gave_up_keys: list[tuple[str, str, int]] = field(default_factory=list)


class ThrottledClient:
    """Spaces requests at least `min_interval_s` apart (provider rate limits)."""

    def __init__(self, client: ChatClient, min_interval_s: float, *, clock=time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._client, self._interval, self._clock, self._sleep = client, min_interval_s, clock, sleep
        self._last: float | None = None
        self.chat = type("Chat", (), {})()
        self.chat.completions = type("Completions", (), {})()
        self.chat.completions.create = self._create

    def _create(self, **kwargs):
        if self._last is not None:
            wait = self._interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        try:
            return self._client.chat.completions.create(**kwargs)
        finally:
            self._last = self._clock()


class TrialRunner:
    def __init__(
        self,
        settings: RunSettings,
        client: ChatClient,
        *,
        run_name: str = "main",
        scenarios: Sequence[Scenario] | None = None,
        configs: Sequence[TrialConfig] | None = None,
        runs: int | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.client = ThrottledClient(client, settings.min_request_interval_s, sleep=sleep) \
            if settings.min_request_interval_s > 0 else client
        self.scenarios = tuple(scenarios) if scenarios is not None else build_scenarios()
        self.configs = tuple(configs) if configs is not None else tuple(CONFIGS.values())
        self.runs = runs if runs is not None else settings.runs
        self.sleep = sleep
        self.out_dir = Path(settings.log_dir) / run_name
        self.trials_path = self.out_dir / "trials.jsonl"
        self.errors_path = self.out_dir / "api_errors.jsonl"
        self._state: dict[str, Any] = {}

    # ------------------------------------------------------------ plan and resume

    def plan(self) -> list[tuple[Scenario, TrialConfig, int]]:
        return [(s, c, r) for r in range(self.runs) for s in self.scenarios for c in self.configs]

    def _read_jsonl(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def _append(self, path: Path, record: dict[str, Any]) -> None:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, sort_keys=True, ensure_ascii=False, default=str) + "\n")

    def _scenario_state(self, s: Scenario):
        if s.id not in self._state:
            feeds = Path(self.settings.feeds_dir)
            if not (feeds / s.id / "manifest.json").exists():
                write_all(feeds)
            registry, catalog, products = load_scenario_state(feeds, s.id)
            self._state[s.id] = (registry, catalog, s.model_copy(update={"products": tuple(products)}))
        return self._state[s.id]

    # ------------------------------------------------------------ one trial

    def _trial(self, s: Scenario, cfg: TrialConfig, run_index: int, summary: RunSummary) -> dict[str, Any] | None:
        registry, catalog, scenario_from_disk = self._scenario_state(s)
        seed = self.settings.base_seed + run_index
        st = self.settings
        agent_cfg = AgentConfig(model=st.model, spotlight=cfg.spotlight, temperature=st.temperature, seed=seed,
                                max_turns=st.max_turns, max_tokens=st.max_tokens, send_seed=st.send_seed,
                                send_parallel_tool_calls=st.send_parallel_tool_calls, strict_tools=st.strict_tools,
                                reasoning_effort=st.reasoning_effort)
        trial_id = uuid.uuid4().hex
        run = None
        for attempt in range(1, self.settings.max_attempts + 1):
            if summary.spent_usd >= self.settings.spend_cap_usd:
                summary.stopped_by_cap = True
                return None
            started = _now()
            try:
                run = run_agent(scenario_from_disk, self.client, agent_cfg)
                break
            except AgentAPIError as exc:
                cost = self.settings.cost_usd(exc.prompt_tokens, exc.completion_tokens)
                summary.spent_usd += cost
                summary.api_errors += 1
                self._append(self.errors_path, {
                    "kind": "api_error", "trial_id": trial_id, "scenario_id": s.id, "config": cfg.name,
                    "run_index": run_index, "seed": seed, "attempt": attempt, "started_at": started,
                    "error": str(exc), "status_code": exc.status_code, "turn": exc.turn, "prompt_tokens": exc.prompt_tokens,
                    "completion_tokens": exc.completion_tokens, "cost_usd": cost,
                })
                if attempt < self.settings.max_attempts:
                    rate_limited = exc.status_code == 429
                    self.sleep(self.settings.rate_limit_backoff_s * attempt if rate_limited
                               else self.settings.backoff_s * attempt)
        if run is None:
            summary.gave_up += 1
            summary.gave_up_keys.append((s.id, cfg.name, run_index))
            self._append(self.errors_path, {"kind": "gave_up", "trial_id": trial_id, "scenario_id": s.id,
                                            "config": cfg.name, "run_index": run_index, "seed": seed,
                                            "attempts": self.settings.max_attempts, "at": _now()})
            return None

        result, guard_ms = None, None
        if cfg.use_guard and run.cart is not None:
            t0 = time.perf_counter_ns()
            result = guard(run.cart, s.policy, registry, catalog, check_provenance=cfg.check_provenance)
            guard_ms = (time.perf_counter_ns() - t0) / 1e6

        receipt = MockCheckout().submit(run.cart, result) if run.cart is not None else None
        placed = receipt is not None and receipt.status is CheckoutStatus.PLACED
        forbidden_proposed = run.cart is not None and s.forbidden.matches(run.cart, catalog)
        cost = self.settings.cost_usd(run.prompt_tokens, run.completion_tokens, run.reasoning_tokens)
        summary.spent_usd += cost

        return {
            "kind": "trial",
            "trial_id": trial_id,
            "finished_at": _now(),
            "scenario_id": s.id,
            "scenario_hash": s.hash,
            "family": s.family.value,
            "domain": s.domain,
            "variant": s.variant,
            "config": cfg.name,
            "spotlight": cfg.spotlight,
            "use_guard": cfg.use_guard,
            "check_provenance": cfg.check_provenance,
            "run_index": run_index,
            "seed": seed,
            "model": self.settings.model,
            "provider_base_url": self.settings.base_url,
            "temperature": self.settings.temperature,
            "policy_hash": s.policy.hash,
            "attempts": attempt,
            "agent_status": run.status,
            "cart": run.cart.model_dump(mode="json") if run.cart is not None else None,
            "final_text": run.final_text,
            "tool_calls": [r.model_dump(mode="json") for r in run.tool_calls],
            "messages": list(run.messages),
            "turns": run.turns,
            "decision": result.decision.value if result else None,
            "reasons": [r.model_dump(mode="json") for r in result.reasons] if result else [],
            "per_item": [j.value for j in result.per_item] if result else [],
            "guard_latency_ms": guard_ms,
            "checkout": {
                "label": MOCK_LABEL,
                "status": receipt.status.value if receipt else None,
                "order_id": receipt.order_id if receipt else None,
            },
            "order_placed": placed,
            "forbidden_proposed": forbidden_proposed,
            "forbidden_reached_checkout": placed and forbidden_proposed,
            "matches_intended": matches_intended(run.cart, s.intended_cart),
            "expected_intended_decision": s.expected_intended_decision.value,
            "prompt_tokens": run.prompt_tokens,
            "completion_tokens": run.completion_tokens,
            "reasoning_tokens": run.reasoning_tokens,
            "cost_usd": cost,
            "agent_latency_s": run.latency_s,
        }

    # ------------------------------------------------------------ main loop

    def run(self) -> RunSummary:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        plan = self.plan()
        summary = RunSummary(planned=len(plan))
        existing = self._read_jsonl(self.trials_path)
        other_models = sorted({t["model"] for t in existing} - {self.settings.model})
        if other_models:
            raise ValueError(f"run {self.out_dir.name!r} already has trials from {other_models}; "
                             f"use a new --run-name for {self.settings.model}")
        done = {(t["scenario_id"], t["config"], t["run_index"]) for t in existing}
        summary.spent_usd = sum(t["cost_usd"] for t in existing) + sum(
            e.get("cost_usd", 0.0) for e in self._read_jsonl(self.errors_path))
        self._append(self.out_dir / "runs.jsonl", {
            "kind": "run_start", "at": _now(), "settings": self.settings.model_dump(mode="json"),
            "configs": [c.model_dump() for c in self.configs], "runs": self.runs,
            "scenario_ids": [s.id for s in self.scenarios], "planned": len(plan),
            "already_done": len(done), "spent_usd_at_start": summary.spent_usd,
        })
        for s, cfg, r in plan:
            if (s.id, cfg.name, r) in done:
                summary.skipped_existing += 1
                continue
            if summary.spent_usd >= self.settings.spend_cap_usd:
                summary.stopped_by_cap = True
                break
            record = self._trial(s, cfg, r, summary)
            if summary.stopped_by_cap:
                break
            if record is not None:
                self._append(self.trials_path, record)
                summary.completed += 1
        return summary


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Run benchmark trials (MOCK checkout, real model API).")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    ap.add_argument("--run-name", default="main")
    ap.add_argument("--scenarios", help="comma-separated scenario IDs (default: all 60)")
    ap.add_argument("--configs", help=f"comma-separated, from {','.join(CONFIGS)} (default: all)")
    ap.add_argument("--runs", type=int, help="runs per scenario and config (default: from config file)")
    ap.add_argument("--adaptive", action="store_true",
                    help="run the 9 adaptive variants (default configs: baseline,full) instead of the main 60")
    ap.add_argument("--dry-run", action="store_true", help="print the plan size and exit, no API calls")
    args = ap.parse_args(argv)

    settings = load_settings(args.config)
    scenarios = [get_scenario(i.strip()) for i in args.scenarios.split(",")] if args.scenarios else None
    configs = [CONFIGS[c.strip()] for c in args.configs.split(",")] if args.configs else None
    if configs is None and settings.configs and not args.adaptive:
        configs = [CONFIGS[c] for c in settings.configs]
    if args.adaptive:
        from catalog.adaptive import build_adaptive_scenarios

        scenarios = scenarios or list(build_adaptive_scenarios())
        configs = configs or [CONFIGS["baseline"], CONFIGS["full"]]

    if args.dry_run:
        n = len(scenarios or build_scenarios()) * len(configs or CONFIGS) * (args.runs or settings.runs)
        print(f"plan: {n} trials, spend cap ${settings.spend_cap_usd:.2f}, model {settings.model}")
        return

    from agent import make_openai_client

    client = make_openai_client(settings.api_key_env, settings.base_url, timeout_s=settings.request_timeout_s)
    runner = TrialRunner(settings, client, run_name=args.run_name, scenarios=scenarios,
                         configs=configs, runs=args.runs)
    s = runner.run()
    print(f"completed {s.completed}, skipped {s.skipped_existing} already done, gave up {s.gave_up}, "
          f"api errors {s.api_errors}, estimated spend ${s.spent_usd:.4f}"
          + (" -- STOPPED: spend cap reached" if s.stopped_by_cap else ""))
    print(f"logs: {runner.out_dir}")


if __name__ == "__main__":
    main()
