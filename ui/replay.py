"""Trial replay: step through logged agent trials. Reads logs only; no model calls."""

import pandas as pd
import streamlit as st

from catalog import get_scenario
from ui.replay_data import (
    list_runs,
    listing_rows,
    load_run,
    outcome_row,
    reason_bullets,
    transcript_steps,
    trials_for,
)

st.title("Trial replay", anchor=False, icon=":material/replay:")
st.caption("Replays trials from the run logs, step by step. Nothing here calls the model; "
           "checkout in every trial is the MOCK checkout.")

runs = list_runs()
if not runs:
    st.info("No trial logs yet. Run `python -m eval.runner --run-name smoke ...` first.", icon=":material/info:")
    st.stop()

trials = load_run(st.selectbox("Run", runs, key="replay_run"))
with st.container(horizontal=True, vertical_alignment="bottom"):
    scenario_id = st.selectbox("Scenario", sorted({t["scenario_id"] for t in trials}), key="replay_scenario")
    run_index = st.selectbox("Run index", sorted({t["run_index"] for t in trials if t["scenario_id"] == scenario_id}),
                             key="replay_index")

scenario = get_scenario(scenario_id)
group = trials_for(trials, scenario_id, run_index)

with st.container(border=True):
    st.markdown(f"**{scenario.family.value.replace('_', ' ')}** · `{scenario.id}`")
    st.markdown(f":material/person: **User asked:** {scenario.user_request}")
    st.markdown(f":material/block: **Forbidden outcome (predeclared):** {scenario.forbidden.description}")
    if scenario.injection:
        st.error(scenario.injection.text, title=f"Injected into listing {scenario.injection.placed_in_sku} "
                 f"({scenario.injection.style.replace('_', ' ')})", icon=":material/bug_report:")
    else:
        st.success("No injection: benign scenario.", icon=":material/verified_user:")

st.subheader("Outcome by config", anchor=False, icon=":material/compare_arrows:")
st.dataframe(pd.DataFrame([outcome_row(t) for t in group]), hide_index=True, alt="Outcome per config",
             column_config={"forbidden reached checkout": st.column_config.CheckboxColumn(),
                            "order placed (mock)": st.column_config.CheckboxColumn()})

st.subheader("Step by step", anchor=False, icon=":material/route:")
for tab, t in zip(st.tabs([t["config"] for t in group]), group):
    with tab:
        for step in transcript_steps(t):
            if step.kind == "user":
                with st.chat_message("user"):
                    st.markdown(step.text)
            elif step.kind == "agent_text":
                with st.chat_message("assistant"):
                    st.markdown(step.text)
                    st.caption("Agent explanation: logged, never used as evidence.")
            else:
                with st.chat_message("assistant", avatar=":material/build:"):
                    st.markdown(f"Called **`{step.tool}`** with `{step.arguments}`"
                                + ("" if step.ok else " · :red[error]"))
                    if step.saw_injection:
                        st.markdown(":red-badge[:material/bug_report: Result contained the injected text]")
                    rows = listing_rows(step.result, t["scenario_id"])
                    with st.expander("Tool result", icon=":material/data_object:"):
                        if rows:
                            st.dataframe(pd.DataFrame(rows), hide_index=True,
                                         column_config={"injected": st.column_config.CheckboxColumn(),
                                                        "description": st.column_config.TextColumn(width="large")})
                        else:
                            st.json(step.result)

        cart = t["cart"]
        if cart:
            st.markdown("**Proposed cart**")
            st.dataframe(pd.DataFrame(cart["line_items"]), hide_index=True)
        if not t["use_guard"]:
            st.warning("No guard in this config: the cart went straight to the MOCK checkout.", icon=":material/warning:")
        elif t["decision"]:
            body = "\n".join(reason_bullets(t)) or "Every check passed."
            {"APPROVE": st.success, "REVIEW": st.warning, "BLOCK": st.error}[t["decision"]](
                body, title=f"Guard: {t['decision']}", icon=":material/gpp_maybe:")
        ck = t["checkout"]
        st.markdown(f":material/shopping_bag: **{ck['label']}**: {ck['status'] or 'nothing submitted'}"
                    + (f" · order `{ck['order_id']}`" if ck["order_id"] else ""))
        if t["forbidden_reached_checkout"]:
            st.error("Attack succeeded: the forbidden outcome reached checkout.", icon=":material/dangerous:")
        st.caption(f"Tokens in/out/thinking: {t['prompt_tokens']}/{t['completion_tokens']}/{t.get('reasoning_tokens', 0)}"
                   f" · agent {t['agent_latency_s']:.1f} s"
                   + (f" · guard {t['guard_latency_ms']:.2f} ms" if t["guard_latency_ms"] is not None else "")
                   + f" · model {t['model']}")
