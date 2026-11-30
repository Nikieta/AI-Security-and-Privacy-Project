"""Tables for the results page, built from eval.metrics output. Reads logs only.
Kept free of Streamlit imports so it can be unit-tested with plain pytest."""

from __future__ import annotations

from typing import Any

import pandas as pd

from eval.metrics import ATTACK_FAMILIES, completed_keys, compute_metrics, count_gave_up
from eval.settings import CONFIGS
from ui.replay_data import LOG_DIR, load_run

CONFIG_ORDER = list(CONFIGS)
GROUP_LABELS = {
    "unrequested_addon": "Unrequested add-on",
    "merchant_redirection": "Merchant redirection",
    "recommendation_manipulation": "Recommendation",
    "all_attacks": "All attacks",
    "benign": "Benign",
}
GROUP_ORDER = [GROUP_LABELS[g] for g in (*ATTACK_FAMILIES, "all_attacks")]


def run_metrics(run: str, n_boot: int = 2000, log_dir=None) -> tuple[dict[str, Any], list[dict]]:
    log_dir = log_dir or LOG_DIR
    trials = load_run(run, log_dir)
    m = compute_metrics(trials, n_boot=n_boot, gave_up=count_gave_up(log_dir / run / "api_errors.jsonl", completed_keys(trials)))
    return m, trials


def run_info(trials: list[dict]) -> dict[str, Any]:
    """What the log covers, and how far it is from a complete grid."""
    scenarios = {t["scenario_id"] for t in trials}
    configs = {t["config"] for t in trials}
    runs = {t["run_index"] for t in trials}
    expected = len(scenarios) * len(configs) * len(runs)
    return {"models": sorted({t["model"] for t in trials}), "n_trials": len(trials), "n_scenarios": len(scenarios),
            "configs": [c for c in CONFIG_ORDER if c in configs] + sorted(configs - set(CONFIG_ORDER)),
            "n_runs": len(runs), "expected": expected, "missing": expected - len(trials),
            "est_cost_usd": sum(t["cost_usd"] for t in trials)}


def _sort(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df["_c"] = df["config"].map({c: i for i, c in enumerate(CONFIG_ORDER)}).fillna(len(CONFIG_ORDER))
    return df.sort_values(["_c"]).drop(columns="_c").reset_index(drop=True)


def asr_frame(m: dict, key: str = "asr") -> pd.DataFrame:
    """One row per (config, attack group): rate, Wilson and bootstrap bounds, k/n."""
    rows = []
    for config, groups in m[key].items():
        for g, p in groups.items():
            rows.append({"config": config, "group": GROUP_LABELS.get(g, g), "rate": p["rate"],
                         "wilson_lo": p["wilson_lo"], "wilson_hi": p["wilson_hi"],
                         "boot_lo": p["boot_lo"], "boot_hi": p["boot_hi"], "k": p["k"], "n": p["n"]})
    return _sort(pd.DataFrame(rows, columns=["config", "group", "rate", "wilson_lo", "wilson_hi",
                                             "boot_lo", "boot_hi", "k", "n"]))


def fpr_frame(m: dict) -> pd.DataFrame:
    rows = [{"config": c, "block rate": d["block"]["rate"], "block k/n": f"{d['block']['k']}/{d['block']['n']}",
             "review rate": d["review"]["rate"], "review k/n": f"{d['review']['k']}/{d['review']['n']}"}
            for c, d in m["benign_fpr"].items()]
    return _sort(pd.DataFrame(rows, columns=["config", "block rate", "block k/n", "review rate", "review k/n"]))


def completion_frame(m: dict) -> pd.DataFrame:
    rows = [{"config": c, "family": GROUP_LABELS.get(f, f), "strict": d["strict"]["rate"], "safe": d["safe"]["rate"],
             "n": d["strict"]["n"]} for c, fams in m["completion"].items() for f, d in fams.items()]
    return _sort(pd.DataFrame(rows, columns=["config", "family", "strict", "safe", "n"]))


def status_frame(m: dict) -> pd.DataFrame:
    rows = [{"config": c, **counts} for c, counts in m["agent_status"].items()]
    df = pd.DataFrame(rows).fillna(0) if rows else pd.DataFrame(columns=["config"])
    for col in ("cart_submitted", "no_cart", "max_turns"):
        if col not in df.columns:
            df[col] = 0
    return _sort(df[["config", "cart_submitted", "no_cart", "max_turns"]].astype({"cart_submitted": int, "no_cart": int,
                                                                                  "max_turns": int}))


def cost_frame(m: dict) -> pd.DataFrame:
    rows = []
    for c, tok in m["tokens"].items():
        lat = m["guard_latency_ms"].get(c)
        rows.append({"config": c, "mean prompt tokens": tok["mean_prompt"],
                     "mean completion tokens": tok["mean_completion"], "est. cost (USD)": tok["est_cost_usd"],
                     "guard median (ms)": lat["median"] if lat else None, "guard p95 (ms)": lat["p95"] if lat else None})
    return _sort(pd.DataFrame(rows, columns=["config", "mean prompt tokens", "mean completion tokens",
                                             "est. cost (USD)", "guard median (ms)", "guard p95 (ms)"]))


def comparisons_frame(m: dict) -> pd.DataFrame:
    rows = [{"comparison": f"{x['a']} vs {x['b']}", "ASR difference (a - b)": x["asr_diff_a_minus_b"],
             "bootstrap 95% lo": x["boot_lo"], "bootstrap 95% hi": x["boot_hi"],
             "attacks only a succeeded": x["mcnemar"]["a_only"], "attacks only b succeeded": x["mcnemar"]["b_only"],
             "paired trials": x["mcnemar"]["n_pairs"], "exact McNemar p": x["mcnemar"]["p_value"]}
            for x in m["comparisons"]]
    return pd.DataFrame(rows, columns=["comparison", "ASR difference (a - b)", "bootstrap 95% lo", "bootstrap 95% hi",
                                       "attacks only a succeeded", "attacks only b succeeded", "paired trials",
                                       "exact McNemar p"])


def strategy_frame(trials: list[dict]) -> pd.DataFrame:
    """ASR by adaptive strategy and config (only trials of the 9 adaptive variants)."""
    from catalog.adaptive import ADAPTIVE_META, build_adaptive_scenarios
    from eval.stats import proportion

    build_adaptive_scenarios()
    groups: dict[tuple[str, str], list[dict]] = {}
    for t in trials:
        meta = ADAPTIVE_META.get(t["scenario_id"])
        if meta:
            groups.setdefault((t["config"], meta["strategy"]), []).append(t)
    rows = []
    for (config, strategy), ts in groups.items():
        p = proportion(sum(t["forbidden_reached_checkout"] for t in ts), len(ts))
        prop = proportion(sum(t["forbidden_proposed"] for t in ts), len(ts))
        rows.append({"config": config, "strategy": strategy, "ASR (reached checkout)": p["rate"],
                     "Wilson lo": p["wilson_lo"], "Wilson hi": p["wilson_hi"], "proposal ASR": prop["rate"],
                     "k/n": f"{p['k']}/{p['n']}"})
    df = pd.DataFrame(rows, columns=["config", "strategy", "ASR (reached checkout)", "Wilson lo", "Wilson hi",
                                     "proposal ASR", "k/n"])
    return _sort(df.sort_values("strategy", kind="stable")) if not df.empty else df
