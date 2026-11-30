"""AP2 Guard app: guard playground, trial replay and results.

Run: streamlit run ui/app.py
"""

import streamlit as st

st.navigation([
    st.Page("playground.py", title="Guard playground", icon=":material/shield_lock:", default=True),
    st.Page("replay.py", title="Trial replay", icon=":material/replay:"),
    st.Page("results.py", title="Results", icon=":material/query_stats:"),
]).run()
