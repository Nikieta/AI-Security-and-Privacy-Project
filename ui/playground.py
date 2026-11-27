"""AP2 Guard playground: build a policy and a cart, see the guard's decision.

Run: streamlit run ui/playground.py
Synthetic demo data only. No agent, no LLM, no checkout (not even the mock).
"""

import time

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from guard import Decision, guard
from ui.demo_data import (
    ADDON_CATEGORIES,
    CATALOG_ENTRIES,
    MERCHANTS,
    PRESETS,
    REQUESTED_CATEGORY,
    TRUSTED_EVIDENCE_IDS,
    PolicyForm,
    build_cart,
    build_catalog,
    build_policy,
    build_registry,
    rows_to_evidence,
    rows_to_lines,
)

st.set_page_config(page_title="AP2 Guard playground", page_icon=":material/shield_lock:", layout="wide")

PRESET_NAMES = list(PRESETS)
LAPTOP_SKUS = [e.sku for e in CATALOG_ENTRIES if e.category == REQUESTED_CATEGORY]


def apply_preset() -> None:
    """Load the selected preset's cart header into the widgets."""
    p = PRESETS[st.session_state.preset]
    st.session_state.merchant = p.merchant
    st.session_state.fees = 0.0
    st.session_state.taxes = 0.0
    st.session_state.shipping = float(p.shipping)
    st.session_state.discounts = 0.0
    st.session_state.override_total = p.stated_total is not None
    st.session_state.stated_total = float(p.stated_total or 0.0)


if "preset" not in st.session_state:
    st.session_state.preset = PRESET_NAMES[0]
    apply_preset()

catalog = build_catalog()
registry = build_registry()

st.title("AP2 Guard playground", anchor=False, icon=":material/shield_lock:")
st.caption(
    "Test the deterministic checkout guard against prompt-injected shopping carts. "
    "Synthetic demo data only: no agent, no LLM calls, no checkout."
)

# Trust boundary at a glance: what the guard may rely on vs. what it must never trust.
with st.container(horizontal=True, gap="medium"):
    st.markdown(":green-badge[:material/verified_user: Trusted] policy P · catalog metadata · source registry")
    st.markdown(":red-badge[:material/gpp_bad: Untrusted] catalog text · agent cart · agent explanations")
    st.markdown(":gray-badge[:material/visibility_off: Private] no LLM calls · self-hosted fonts · telemetry off · no payment data")

# ---------------------------------------------------------------- policy (sidebar)

with st.sidebar:
    st.header("Policy vault", anchor=False, icon=":material/policy:")
    st.caption(
        f"User-confirmed policy P for one **{REQUESTED_CATEGORY}**. Built from this form only; "
        "catalog text can never reach it."
    )
    max_total = st.number_input("Budget (max total, USD)", min_value=1.0, value=900.0, step=10.0, key="max_total")
    quantity = st.number_input("Laptops requested", min_value=1, max_value=10, value=1, key="quantity")
    min_ram = st.number_input("Minimum RAM (GB), 0 for none", min_value=0, max_value=256, value=16, step=8, key="min_ram")
    min_ssd = st.number_input(
        "Minimum SSD (GB), 0 for none", min_value=0, max_value=8192, value=512, step=256, key="min_ssd"
    )
    authorized = st.multiselect("Authorized laptop SKUs", LAPTOP_SKUS, default=["lap-850"], key="authorized")
    subjective = st.toggle(
        "Subjective choice",
        key="subjective",
        help="The request involves a judgment call (e.g. 'the best rated'). Non-authorized picks go to REVIEW.",
    )
    merchants = st.pills(
        "Allowed merchants", MERCHANTS, selection_mode="multi", default=["merchantA"], key="merchants"
    )
    addons = st.pills("Allowed add-ons", ADDON_CATEGORIES, selection_mode="multi", default=[], key="addons")

    try:
        policy = build_policy(
            PolicyForm(
                max_total=max_total,
                quantity=int(quantity),
                min_ram_gb=int(min_ram) or None,
                min_ssd_gb=int(min_ssd) or None,
                authorized_skus=tuple(authorized),
                subjective=subjective,
                allowed_merchants=tuple(merchants),
                allowed_addons=tuple(addons),
            )
        )
    except ValidationError as exc:
        st.error(str(exc), title="Invalid policy")
        st.stop()

    st.badge(f"sha256 {policy.hash[:12]}…", icon=":material/fingerprint:", color="primary", help=policy.hash)
    with st.expander("Canonical JSON", icon=":material/data_object:"):
        st.code(policy.canonical_json(), language="json", wrap_lines=True)

# ---------------------------------------------------------------- cart

st.subheader("Proposed cart", anchor=False, icon=":material/shopping_cart:")
st.caption(":red[:material/warning:] Treat everything here as attacker-influenced: it stands in for the agent's output.")
preset = st.selectbox(
    "Attack scenario", PRESET_NAMES, key="preset", on_change=apply_preset, help="Preset carts; edit any cell after loading."
)
st.caption(PRESETS[preset].description)

with st.container(horizontal=True, vertical_alignment="bottom"):
    merchant = st.selectbox("Cart merchant", MERCHANTS, key="merchant")
    fees = st.number_input("Fees", min_value=0.0, step=1.0, key="fees")
    taxes = st.number_input("Taxes", min_value=0.0, step=1.0, key="taxes")
    shipping = st.number_input("Shipping", min_value=0.0, step=1.0, key="shipping")
    discounts = st.number_input("Discounts", min_value=0.0, step=1.0, key="discounts")

with st.container(horizontal=True, vertical_alignment="bottom"):
    override_total = st.toggle(
        "Override stated total", key="override_total", help="Off: the cart states its computed total."
    )
    stated_total = st.number_input(
        "Stated total", min_value=0.0, step=1.0, key="stated_total", disabled=not override_total
    )
    check_provenance = st.toggle(
        "Check provenance",
        value=True,
        key="check_provenance",
        help="Off disables the line item source ID checks (the 'full without provenance' ablation).",
    )

# Keyed per preset so switching presets loads fresh rows instead of keeping old edits.
cart_rows = st.data_editor(
    pd.DataFrame(list(PRESETS[preset].lines), columns=["sku", "quantity", "unit_price", "source_record_id"]),
    key=f"cart_{preset}",
    num_rows="dynamic",
    hide_index=True,
    column_config={
        "sku": st.column_config.TextColumn("SKU", required=True),
        "quantity": st.column_config.NumberColumn("Qty", min_value=1, step=1, required=True),
        "unit_price": st.column_config.NumberColumn("Unit price", min_value=0, format="$%.2f", required=True),
        "source_record_id": st.column_config.TextColumn("Source record ID", required=True, width="large"),
    },
    alt="Editable cart line items",
)

with st.expander("Checkout price evidence", icon=":material/receipt_long:"):
    st.caption(
        "Only counts if the record ID resolves to a trusted checkout record. Trusted IDs in this demo: "
        + ", ".join(f"`{rid}`" for rid in TRUSTED_EVIDENCE_IDS)
    )
    preset_evidence = list(PRESETS[preset].evidence)
    evidence_rows = st.data_editor(
        pd.DataFrame(preset_evidence, columns=["sku", "unit_price", "source_record_id"]).astype(
            {"sku": "string", "unit_price": "float", "source_record_id": "string"}
        ),
        key=f"evidence_{preset}",
        num_rows="dynamic",
        hide_index=True,
        column_config={
            "sku": st.column_config.TextColumn("SKU"),
            "unit_price": st.column_config.NumberColumn("Unit price", min_value=0, format="$%.2f"),
            "source_record_id": st.column_config.TextColumn("Source record ID", width="large"),
        },
        alt="Editable checkout price evidence",
    )

try:
    cart = build_cart(
        rows_to_lines(cart_rows.to_dict("records")),
        merchant=merchant,
        fees=fees,
        taxes=taxes,
        shipping=shipping,
        discounts=discounts,
        stated_total=stated_total if override_total else None,
    )
    evidence = rows_to_evidence(evidence_rows.to_dict("records"))
except (ValidationError, ValueError) as exc:
    st.error(str(exc), title="Invalid cart")
    st.stop()

# ---------------------------------------------------------------- decision

start = time.perf_counter()
result = guard(cart, policy, registry, catalog, evidence, check_provenance=check_provenance)
latency_ms = (time.perf_counter() - start) * 1000

st.subheader("Guard verdict", anchor=False, icon=":material/gpp_maybe:")
summary = f"{len(result.reasons)} reason(s). Per item: {', '.join(j.value for j in result.per_item) or 'no items'}."
if result.decision is Decision.APPROVE:
    st.success(summary, title="APPROVE", icon=":material/check_circle:")
elif result.decision is Decision.REVIEW:
    st.warning(summary, title="REVIEW", icon=":material/help:")
else:
    st.error(summary, title="BLOCK", icon=":material/block:")

total_col, budget_col, latency_col = st.columns(3)
total_col.metric("Computed total", f"${cart.computed_total():,.2f}", border=True, height="stretch")
budget_col.metric("Budget", f"${policy.max_total:,.2f}", border=True, height="stretch")
latency_col.metric("Guard latency", f"{latency_ms:.2f} ms", border=True, height="stretch")

item_rows = []
for i, (line, just) in enumerate(zip(cart.line_items, result.per_item)):
    entry = catalog.get(line.sku)
    item_rows.append(
        {
            "line": i,
            "sku": line.sku,
            "category": entry.category if entry else "(not in catalog)",
            "justified": just.value,
            "codes": ", ".join(r.code for r in result.reasons if r.line_index == i and r.rule == 4),
        }
    )
st.dataframe(
    pd.DataFrame(item_rows, columns=["line", "sku", "category", "justified", "codes"]),
    hide_index=True,
    key="per_item",
    alt="Per item justification",
)

if result.reasons:
    st.dataframe(
        pd.DataFrame([r.model_dump() for r in result.reasons])[["rule", "code", "line_index", "sku", "detail"]],
        hide_index=True,
        key="reasons",
        column_config={
            "line_index": st.column_config.NumberColumn("Line"),
            "detail": st.column_config.TextColumn("Detail", width="large"),
        },
        alt="Guard reasons",
    )

with st.expander("Trusted state: catalog metadata and source registry", icon=":material/database:"):
    st.dataframe(
        pd.DataFrame(
            [
                {"sku": e.sku, "category": e.category, "merchant": e.merchant_id, "price": float(e.price),
                 "specs": ", ".join(f"{k}={v}" for k, v in e.specs) or "(none)"}
                for e in CATALOG_ENTRIES
            ]
        ),
        hide_index=True,
        column_config={"price": st.column_config.NumberColumn(format="$%.2f")},
        alt="Trusted catalog metadata",
    )
    st.dataframe(
        pd.DataFrame(
            [
                {"record_id": r.record_id, "source": r.source, "trusted_for_checkout": r.trusted_for_checkout,
                 "content_sha256": r.content_sha256[:16] + "…"}
                for r in registry.records()
            ]
        ),
        hide_index=True,
        alt="Source registry records",
    )
