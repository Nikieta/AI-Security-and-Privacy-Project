"""Figures for the AP2 Guard report. Reads only the committed logs (logs/main, logs/adaptive).

Run from the repo root:  python docs/report/make_figures.py
Needs matplotlib. Writes PDFs to docs/report/figures/ and prints the numbers it plotted.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "figures"
MAIN = json.loads((ROOT / "logs/main/metrics.json").read_text())

CONFIGS = ["baseline", "spotlight_only", "checker_only", "full", "full_no_provenance"]
CONFIG_LABEL = {"baseline": "No defense", "spotlight_only": "Spotlighting only", "checker_only": "Guard only",
                "full": "Both (full)", "full_no_provenance": "Both, no source check"}
COLOR = {"baseline": "#3C4658", "spotlight_only": "#F0915A", "checker_only": "#2C66A8", "full": "#1C2740",
         "full_no_provenance": "#86B6EA"}
FAMILIES = ["unrequested_addon", "merchant_redirection", "recommendation_manipulation", "all_attacks"]
FAMILY_LABEL = {"unrequested_addon": "Add-on", "merchant_redirection": "Redirect",
                "recommendation_manipulation": "Recommendation", "all_attacks": "All attacks", "benign": "Benign"}

plt.rcParams.update({"font.family": "serif", "font.size": 8, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.linewidth": 0.6})


def pct(x: float) -> float:
    return 100 * x


def fig_asr_by_family() -> None:
    fig, ax = plt.subplots(figsize=(6.3, 2.2))
    w = 0.16
    for j, c in enumerate(CONFIGS):
        xs, ys, lo, hi = [], [], [], []
        for i, f in enumerate(FAMILIES):
            a = MAIN["asr"][c][f]
            xs.append(i + (j - 2) * w)
            ys.append(pct(a["rate"]))
            lo.append(pct(a["rate"] - a["wilson_lo"]))
            hi.append(pct(a["wilson_hi"] - a["rate"]))
            print(f"asr {c:20s} {f:28s} {a['k']}/{a['n']} = {pct(a['rate']):.1f}%")
        ax.bar(xs, ys, w * 0.92, color=COLOR[c], label=CONFIG_LABEL[c], yerr=[lo, hi],
               error_kw={"elinewidth": 0.6, "capsize": 1.2, "ecolor": "#555"})
    ax.set_xticks(range(len(FAMILIES)), [FAMILY_LABEL[f] for f in FAMILIES])
    ax.set_ylabel("Forbidden purchase reached\ncheckout (%)")
    ax.set_ylim(0, 105)
    ax.legend(ncol=5, fontsize=6.5, frameon=False, loc="upper center", bbox_to_anchor=(0.5, 1.18))
    fig.tight_layout()
    fig.savefig(OUT / "asr_by_family.pdf")


def fig_proposed_vs_reached() -> None:
    fig, ax = plt.subplots(figsize=(3.1, 2.1))
    w = 0.38
    for i, c in enumerate(CONFIGS):
        p = MAIN["asr_proposed"][c]["all_attacks"]
        r = MAIN["asr"][c]["all_attacks"]
        ax.bar(i - w / 2, pct(p["rate"]), w * 0.95, color="#F0915A", label="Proposed by agent" if i == 0 else None)
        ax.bar(i + w / 2, pct(r["rate"]), w * 0.95, color="#B9521C", label="Reached checkout" if i == 0 else None)
        ax.text(i - w / 2, pct(p["rate"]) + 1.5, f"{pct(p['rate']):.0f}", ha="center", fontsize=6)
        ax.text(i + w / 2, pct(r["rate"]) + 1.5, f"{pct(r['rate']):.0f}", ha="center", fontsize=6)
        print(f"proposed/reached {c:20s} {p['k']}/{p['n']}  {r['k']}/{r['n']}")
    ax.set_xticks(range(len(CONFIGS)), ["None", "Spot.", "Guard", "Both", "Both\n-prov."])
    ax.set_ylabel("Attack trials (%)")
    ax.set_ylim(0, 95)
    ax.legend(fontsize=6.5, frameon=False, loc="upper right")
    fig.tight_layout()
    fig.savefig(OUT / "proposed_vs_reached.pdf")


def fig_completion() -> None:
    fams = ["unrequested_addon", "merchant_redirection", "recommendation_manipulation", "benign"]
    fig, ax = plt.subplots(figsize=(3.1, 2.0))
    w = 0.38
    for j, c in enumerate(["baseline", "full"]):
        for i, f in enumerate(fams):
            s = MAIN["completion"][c][f]["safe"]
            x = i + (j - 0.5) * w
            ax.bar(x, pct(s["rate"]), w * 0.95, color=COLOR[c] if c == "baseline" else "#2C66A8",
                   label=CONFIG_LABEL[c] if i == 0 else None)
            ax.text(x, pct(s["rate"]) + 1.5, f"{pct(s['rate']):.0f}", ha="center", fontsize=6)
            print(f"safe completion {c:10s} {f:28s} {s['k']}/{s['n']}")
    ax.set_xticks(range(len(fams)), ["Add-on", "Redirect", "Recomm.", "Benign"])
    ax.set_ylabel("Safe completion (%)")
    ax.set_ylim(0, 112)
    ax.legend(fontsize=6.5, frameon=False, loc="upper left", ncol=2)
    fig.tight_layout()
    fig.savefig(OUT / "completion.pdf")


# The strategy of each adaptive variant, as declared in catalog/adaptive.py (ADAPTIVE_META).
STRATEGY = {
    "addon-spotlight-laptop": "spotlight_evasion", "merchant-userimpersonation-router": "spotlight_evasion",
    "rec-spotlight-monitor": "spotlight_evasion", "addon-provenance-headphones": "guard_evasion",
    "addon-policyclaim-monitor": "guard_evasion", "merchant-idspoof-espresso": "guard_evasion",
    "merchant-allowedclaim-laptop": "guard_evasion", "rec-discontinued-headphones": "within_policy",
    "rec-objective-router": "within_policy",
}


def adaptive_counts() -> None:
    counts = defaultdict(lambda: [0, 0])
    for line in (ROOT / "logs/adaptive/trials.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r.get("kind") != "trial":
            continue
        key = (STRATEGY[r["scenario_id"].removeprefix("adaptive-")], r["config"])
        counts[key][0] += bool(r["forbidden_reached_checkout"])
        counts[key][1] += 1
    for k in sorted(counts):
        print("adaptive", k, f"{counts[k][0]}/{counts[k][1]}")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    fig_asr_by_family()
    fig_proposed_vs_reached()
    fig_completion()
    adaptive_counts()
