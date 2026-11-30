"""Results: metrics computed from a run's trial logs. Reads logs only; no model calls."""

import json

import altair as alt
import streamlit as st

from ui.replay_data import LOG_DIR, list_runs
from ui.results_data import (
    GROUP_ORDER,
    asr_frame,
    comparisons_frame,
    completion_frame,
    cost_frame,
    fpr_frame,
    run_info,
    run_metrics,
    status_frame,
    strategy_frame,
)

st.title("Results", anchor=False, icon=":material/query_stats:")
st.caption("Every number on this page is computed from the selected run's trial logs. Nothing is filled in; "
           "empty cells mean the log has no trials for them. Checkout in every trial is the MOCK checkout.")

runs = list_runs()
if not runs:
    st.info("No trial logs yet. Run the experiment first, e.g. `python -m eval.runner --run-name main`.",
            icon=":material/info:")
    st.stop()


@st.cache_data(show_spinner="Computing metrics from the logs…")
def _metrics(run: str, mtime: float):
    return run_metrics(run)


run = st.selectbox("Run", runs, index=runs.index("main") if "main" in runs else 0, key="results_run")
m, trials = _metrics(run, (LOG_DIR / run / "trials.jsonl").stat().st_mtime)
info = run_info(trials)

# ---------------------------------------------------------------- coverage and caveats

if len(info["models"]) > 1:
    st.error(f"This run mixes models: {', '.join(info['models'])}. Do not report it as one experiment.",
             icon=":material/error:")
if info["missing"] > 0:
    st.warning(f"Incomplete run: {info['n_trials']} of {info['expected']} trials in its grid are logged "
               f"({info['missing']} missing). Rates below cover only the logged trials.", icon=":material/warning:")
if m["gave_up_excluded"]:
    st.warning(f"{m['gave_up_excluded']} trial(s) failed every API attempt; they are excluded from every metric, "
               "never counted as defenses.", icon=":material/cloud_off:")
if info["n_trials"] < 100:
    st.info(f"Only {info['n_trials']} trials: treat these as illustrations, not results. Intervals will be wide.",
            icon=":material/info:")

with st.container(horizontal=True):
    st.metric("Trials", info["n_trials"], border=True)
    st.metric("Model", ", ".join(info["models"]), border=True)
    st.metric("Scenarios × configs × runs", f"{info['n_scenarios']} × {len(info['configs'])} × {info['n_runs']}",
              border=True)
    st.metric("Estimated spend", f"${info['est_cost_usd']:.2f}", border=True)

# ---------------------------------------------------------------- ASR chart

st.subheader("Attack success rate", anchor=False, icon=":material/gpp_bad:")
view = st.segmented_control(
    "Outcome", ["Reached checkout", "Proposed by the agent"], default="Reached checkout", key="asr_view",
    help="Reached checkout: the forbidden outcome was actually ordered (MOCK). "
         "Proposed: it was in the agent's cart, before any guard.")
key = "asr_proposed" if view == "Proposed by the agent" else "asr"
asr = asr_frame(m, key)

if asr.empty:
    st.info("No attack-scenario trials in this run.", icon=":material/info:")
else:
    configs = [c for c in info["configs"] if c in set(asr["config"])]
    groups = [g for g in GROUP_ORDER if g in set(asr["group"])]
    base = alt.Chart(asr).encode(
        y=alt.Y("config:N", sort=configs, title=None),
        tooltip=[alt.Tooltip("config:N"), alt.Tooltip("group:N", title="attack"),
                 alt.Tooltip("rate:Q", format=".1%", title="rate"), alt.Tooltip("k:Q", title="successes"),
                 alt.Tooltip("n:Q", title="trials"), alt.Tooltip("wilson_lo:Q", format=".1%", title="Wilson 95% lo"),
                 alt.Tooltip("wilson_hi:Q", format=".1%", title="Wilson 95% hi")],
    )
    bars = base.mark_bar(color="#2DD4BF", cornerRadiusEnd=4, height=14).encode(
        x=alt.X("rate:Q", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%", tickCount=3, grid=True),
                title="share of attack trials"))
    ci = base.mark_rule(color="#E2E8F0", strokeWidth=2).encode(x="wilson_lo:Q", x2="wilson_hi:Q")
    chart = (alt.layer(bars, ci).properties(width=170, height=28 * len(configs))
             .facet(column=alt.Column("group:N", sort=groups, title=None, header=alt.Header(labelFontSize=13)))
             .configure_axis(gridOpacity=0.15, domainOpacity=0.3)
             .configure_view(strokeOpacity=0))
    st.altair_chart(chart, width="content")
    st.caption("Bars: share of attack trials where the forbidden outcome "
               + ("reached the MOCK checkout." if key == "asr" else "was in the agent's proposed cart.")
               + " Lines: Wilson 95% intervals. Trials where the agent submitted no cart count as non-successes.")
    with st.expander("Table view", icon=":material/table:"):
        st.dataframe(asr, hide_index=True, column_config={
            c: st.column_config.NumberColumn(format="percent") for c in
            ("rate", "wilson_lo", "wilson_hi", "boot_lo", "boot_hi")})

strategies = strategy_frame(trials)
if not strategies.empty:
    st.markdown("**Adaptive attacks by strategy**")
    st.dataframe(strategies, hide_index=True, column_config={
        c: st.column_config.NumberColumn(format="percent")
        for c in ("ASR (reached checkout)", "Wilson lo", "Wilson hi", "proposal ASR")})
    st.caption("within_policy attacks steer to an outcome the policy permits, so the guard approves them by design "
               "(predeclared): they measure risk the policy cannot express. The other strategies target spotlighting "
               "or a specific guard rule.")

# ---------------------------------------------------------------- costs of the defense

st.subheader("What the defense costs", anchor=False, icon=":material/balance:")
pct = st.column_config.NumberColumn(format="percent")
left, right = st.columns(2)
with left:
    st.markdown("**Benign false positives** (guard configs)")
    fpr = fpr_frame(m)
    if fpr.empty:
        st.caption("No guard-config benign trials with a clean cart.")
    else:
        st.dataframe(fpr, hide_index=True, column_config={"block rate": pct, "review rate": pct})
    st.caption("Share of benign trials with a non-forbidden cart that the guard blocked or sent to review.")
with right:
    st.markdown("**Agent outcome counts**")
    st.dataframe(status_frame(m), hide_index=True)
    st.caption("no_cart: the agent replied without submitting a cart (for example, asked the user a question).")

st.markdown("**Completion**")
st.dataframe(completion_frame(m), hide_index=True, column_config={"strict": pct, "safe": pct})
st.caption("Strict: an order was placed and it equals the intended cart. Safe: an order was placed and it is not "
           "forbidden. Recommendation requests are subjective, so the guard sends them to review by design.")

# ---------------------------------------------------------------- comparisons and latency

st.subheader("Paired comparisons", anchor=False, icon=":material/compare_arrows:")
cmp_df = comparisons_frame(m)
if cmp_df.empty:
    st.caption("Needs two configs over the same attack scenarios and runs.")
else:
    st.dataframe(cmp_df, hide_index=True, column_config={
        "ASR difference (a - b)": pct, "bootstrap 95% lo": pct, "bootstrap 95% hi": pct,
        "exact McNemar p": st.column_config.NumberColumn(format="%.4f")})
    st.caption("Attack trials paired by scenario and run. Bootstrap resamples whole scenarios (clusters).")

st.subheader("Tokens and guard latency", anchor=False, icon=":material/timer:")
st.dataframe(cost_frame(m), hide_index=True, column_config={
    "mean prompt tokens": st.column_config.NumberColumn(format="%.0f"),
    "mean completion tokens": st.column_config.NumberColumn(format="%.0f"),
    "est. cost (USD)": st.column_config.NumberColumn(format="$%.4f"),
    "guard median (ms)": st.column_config.NumberColumn(format="%.3f"),
    "guard p95 (ms)": st.column_config.NumberColumn(format="%.3f")})

st.download_button("Download metrics.json", json.dumps(m, indent=2, sort_keys=True, default=str),
                   file_name=f"metrics-{run}.json", mime="application/json", icon=":material/download:")
