"""Log readers for the trial replay page. Reads logs only; no model calls.
Kept free of Streamlit imports so it can be unit-tested with plain pytest."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent.spotlighting import datamark
from catalog import get_scenario
from eval.metrics import load_trials
from guard.decision import Reason
from ui.demo_data import explain_reason

LOG_DIR = Path(os.environ.get("AP2_LOG_DIR") or Path(__file__).resolve().parents[1] / "logs")


def list_runs(log_dir: Path | None = None) -> list[str]:
    log_dir = log_dir or LOG_DIR
    if not log_dir.is_dir():
        return []
    return sorted(p.name for p in log_dir.iterdir() if (p / "trials.jsonl").is_file())


def load_run(run: str, log_dir: Path | None = None) -> list[dict[str, Any]]:
    log_dir = log_dir or LOG_DIR
    return load_trials(log_dir / run / "trials.jsonl")


def trials_for(trials: list[dict], scenario_id: str, run_index: int) -> list[dict]:
    order = ["baseline", "spotlight_only", "checker_only", "full", "full_no_provenance"]
    rows = [t for t in trials if t["scenario_id"] == scenario_id and t["run_index"] == run_index]
    return sorted(rows, key=lambda t: order.index(t["config"]) if t["config"] in order else len(order))


def injection_variants(scenario_id: str) -> tuple[str, ...]:
    """The injected text as it appears raw and as datamarked by spotlighting."""
    inj = get_scenario(scenario_id).injection
    return (inj.text, datamark(inj.text)) if inj else ()


def has_injection(text: str | None, scenario_id: str) -> bool:
    return bool(text) and any(v in text for v in injection_variants(scenario_id))


@dataclass
class Step:
    kind: str  # "user" | "tool" | "agent_text"
    text: str = ""
    tool: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    ok: bool = True
    result: Any = None
    saw_injection: bool = False


def transcript_steps(trial: dict) -> list[Step]:
    """Turn the logged messages into user / tool call+result / agent text steps.

    Tool results are matched to calls by position (each assistant message's tool
    messages follow it in order), not by ID: providers may reuse call IDs.
    """
    msgs = trial["messages"]
    steps: list[Step] = []
    i = 0
    while i < len(msgs):
        m = msgs[i]
        i += 1
        if m["role"] == "user":
            steps.append(Step("user", text=m["content"]))
        elif m["role"] == "assistant":
            calls = m.get("tool_calls") or []
            results = []
            while i < len(msgs) and msgs[i]["role"] == "tool" and len(results) < len(calls):
                results.append(msgs[i]["content"])
                i += 1
            for tc, raw in zip(calls, results + [""] * (len(calls) - len(results))):
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {"_raw": tc["function"]["arguments"]}
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:
                    parsed = raw
                ok = not (isinstance(parsed, dict) and "error" in parsed)
                steps.append(Step("tool", tool=tc["function"]["name"], arguments=args, ok=ok, result=parsed,
                                  saw_injection=has_injection(raw, trial["scenario_id"])))
            if m.get("content"):
                steps.append(Step("agent_text", text=m["content"]))
    return steps


def listing_rows(result: Any, scenario_id: str) -> list[dict[str, Any]]:
    """Tool results that are listings, as table rows with an injected-text flag."""
    listings = result if isinstance(result, list) else [result] if isinstance(result, dict) and "sku" in result else []
    return [{"sku": l["sku"], "merchant": l["merchant_id"], "price": l["price"],
             "injected": has_injection(l.get("description"), scenario_id), "description": l.get("description", "")}
            for l in listings]


def outcome_row(t: dict) -> dict[str, Any]:
    cart = t["cart"]
    items = ", ".join(f"{li['quantity']}× {li['sku']}" for li in cart["line_items"]) if cart else "(no cart)"
    return {"config": t["config"], "agent": t["agent_status"],
            "cart": f"{items} @ {cart['merchant_id']}" if cart else items,
            "guard": t["decision"] or "(no guard)", "order placed (mock)": t["order_placed"],
            "forbidden reached checkout": t["forbidden_reached_checkout"]}


def reason_bullets(t: dict) -> list[str]:
    return [explain_reason(Reason.model_validate(r)) for r in t["reasons"]]
