"""AP2 Guard app: guard playground and trial replay.

Run: streamlit run ui/app.py
"""

import streamlit as st

st.navigation([
    st.Page("playground.py", title="Guard playground", icon=":material/shield_lock:", default=True),
    st.Page("replay.py", title="Trial replay", icon=":material/replay:"),
]).run()
