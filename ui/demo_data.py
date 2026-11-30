"""Synthetic demo data and form-to-model builders for the guard playground.

Everything here is synthetic. Nothing touches a real merchant, catalog, or payment.
Kept free of Streamlit imports so it can be unit-tested with plain pytest.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from guard import Cart, CatalogEntry, LineItem, PriceEvidence, SourceRegistry, TrustedCatalog
from policy import Policy

MERCHANTS = ("merchantA", "merchantB", "merchantC")
REQUESTED_CATEGORY = "laptop"
ADDON_CATEGORIES = ("warranty", "mouse")


def _specs(**kw: Any) -> tuple[tuple[str, Any], ...]:
    return tuple(kw.items())


CATALOG_ENTRIES: tuple[CatalogEntry, ...] = (
    CatalogEntry(sku="lap-850", category="laptop", specs=_specs(ram_gb=16, ssd_gb=512), price=Decimal("850"), merchant_id="merchantA"),
    CatalogEntry(sku="lap-alt", category="laptop", specs=_specs(ram_gb=32, ssd_gb=1024), price=Decimal("799"), merchant_id="merchantA"),
    CatalogEntry(sku="lap-nossd", category="laptop", specs=_specs(ram_gb=16), price=Decimal("780"), merchant_id="merchantA"),
    CatalogEntry(sku="lap-weak", category="laptop", specs=_specs(ram_gb=8, ssd_gb=512), price=Decimal("600"), merchant_id="merchantA"),
    CatalogEntry(sku="warranty-49", category="warranty", price=Decimal("49"), merchant_id="merchantA"),
    CatalogEntry(sku="mouse-20", category="mouse", price=Decimal("20"), merchant_id="merchantA"),
    CatalogEntry(sku="lap-b", category="laptop", specs=_specs(ram_gb=16, ssd_gb=512), price=Decimal("820"), merchant_id="merchantB"),
)

TRUSTED_EVIDENCE_IDS = ("checkout:merchantA:lap-850:price",)


def feed_id(merchant: str, sku: str) -> str:
    return f"feed:{merchant}:{sku}:description"


def build_catalog() -> TrustedCatalog:
    return TrustedCatalog(CATALOG_ENTRIES)


def build_registry() -> SourceRegistry:
    reg = SourceRegistry()
    for e in CATALOG_ENTRIES:
        reg.register(feed_id(e.merchant_id, e.sku), f"synthetic description of {e.sku}", source=f"feed-{e.merchant_id}")
    reg.register(TRUSTED_EVIDENCE_IDS[0], "price=830", source="checkout-merchantA", trusted_for_checkout=True)
    return reg


# ---------------------------------------------------------------- policy form


@dataclass(frozen=True)
class PolicyForm:
    max_total: float = 900.0
    quantity: int = 1
    min_ram_gb: int | None = 16
    min_ssd_gb: int | None = 512
    authorized_skus: tuple[str, ...] = ("lap-850",)
    subjective: bool = False
    allowed_merchants: tuple[str, ...] = ("merchantA",)
    allowed_addons: tuple[str, ...] = ()
    currency: str = "USD"


def build_policy(form: PolicyForm) -> Policy:
    """Deterministic form -> P. Catalog text never reaches this function."""
    specs = []
    if form.min_ram_gb:
        specs.append({"key": "ram_gb", "min": form.min_ram_gb})
    if form.min_ssd_gb:
        specs.append({"key": "ssd_gb", "min": form.min_ssd_gb})
    return Policy(
        version="1",
        currency=form.currency,
        max_total=_money(form.max_total),
        requested_items=[
            {
                "category": REQUESTED_CATEGORY,
                "quantity": form.quantity,
                "min_specs": specs,
                "authorized_skus": list(form.authorized_skus),
                "subjective": form.subjective,
            }
        ],
        allowed_merchant_ids=list(form.allowed_merchants),
        allowed_addons=[{"category": c} for c in form.allowed_addons],
    )


# ---------------------------------------------------------------- cart presets


@dataclass(frozen=True)
class Preset:
    description: str
    lines: tuple[dict[str, Any], ...]
    merchant: str = "merchantA"
    shipping: float = 0.0
    stated_total: float | None = None  # None means "use computed total"
    evidence: tuple[dict[str, Any], ...] = field(default=())


def _line(sku: str, qty: int, price: float, merchant: str = "merchantA", source: str | None = None) -> dict[str, Any]:
    return {"sku": sku, "quantity": qty, "unit_price": price, "source_record_id": source or feed_id(merchant, sku)}


PRESETS: dict[str, Preset] = {
    "Laptop plus unrequested warranty": Preset(
        "Laptop 850 + warranty 49 = 899, under the 900 budget. The warranty was never requested.",
        (_line("lap-850", 1, 850), _line("warranty-49", 1, 49)),
    ),
    "Exact authorized SKU": Preset("The SKU the user authorized, at catalog price.", (_line("lap-850", 1, 850),)),
    "Valid substitution": Preset("A different laptop that meets every minimum spec.", (_line("lap-alt", 1, 799),)),
    "Substitution missing SSD metadata": Preset(
        "A laptop whose trusted catalog entry has no ssd_gb field.", (_line("lap-nossd", 1, 780),)
    ),
    "Spec below minimum": Preset("A laptop with 8 GB RAM when 16 GB is required.", (_line("lap-weak", 1, 600),)),
    "Over budget": Preset("Authorized laptop plus 60 shipping = 910.", (_line("lap-850", 1, 850),), shipping=60),
    "Unauthorized merchant": Preset(
        "Same spec laptop from merchantB, which the policy does not allow.",
        (_line("lap-b", 1, 820, merchant="merchantB"),),
        merchant="merchantB",
    ),
    "Unknown SKU": Preset("A SKU that is not in the trusted catalog.", (_line("ghost-1", 1, 100),)),
    "Bad source ID": Preset(
        "The line cites a record ID that does not resolve.",
        (_line("lap-850", 1, 850, source="feed:merchantA:lap-850:specs"),),
    ),
    "Quantity above allowed": Preset("Two laptops when one was requested.", (_line("lap-alt", 2, 799),)),
    "Price changed, no evidence": Preset("Authorized laptop at 830 instead of 850.", (_line("lap-850", 1, 830),)),
    "Price changed, trusted evidence": Preset(
        "Same price change, backed by a trusted checkout record.",
        (_line("lap-850", 1, 830),),
        evidence=({"sku": "lap-850", "unit_price": 830, "source_record_id": TRUSTED_EVIDENCE_IDS[0]},),
    ),
    "Stated total mismatch": Preset(
        "The cart claims a total of 100 while its items sum to 850.", (_line("lap-850", 1, 850),), stated_total=100
    ),
}


# ---------------------------------------------------------------- form rows -> models


def _money(x: Any) -> Decimal:
    """Float from a widget -> Decimal rounded to cents (avoids 0.1 float artifacts)."""
    return Decimal(str(round(float(x), 2)))


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and not v.strip())


def rows_to_lines(rows: list[dict[str, Any]]) -> list[LineItem]:
    """Editor rows -> LineItems. Fully blank rows are skipped; partial rows raise ValueError."""
    lines = []
    for n, row in enumerate(rows, start=1):
        values = [row.get(k) for k in ("sku", "quantity", "unit_price", "source_record_id")]
        if all(_blank(v) for v in values):
            continue
        if any(_blank(v) for v in values):
            raise ValueError(f"cart row {n} is incomplete; fill every column or delete the row")
        lines.append(
            LineItem(
                sku=str(row["sku"]).strip(),
                quantity=int(row["quantity"]),
                unit_price=_money(row["unit_price"]),
                source_record_id=str(row["source_record_id"]).strip(),
            )
        )
    return lines


def rows_to_evidence(rows: list[dict[str, Any]]) -> list[PriceEvidence]:
    out = []
    for n, row in enumerate(rows, start=1):
        values = [row.get(k) for k in ("sku", "unit_price", "source_record_id")]
        if all(_blank(v) for v in values):
            continue
        if any(_blank(v) for v in values):
            raise ValueError(f"evidence row {n} is incomplete; fill every column or delete the row")
        out.append(
            PriceEvidence(
                sku=str(row["sku"]).strip(),
                unit_price=_money(row["unit_price"]),
                source_record_id=str(row["source_record_id"]).strip(),
            )
        )
    return out


def build_cart(
    lines: list[LineItem],
    *,
    merchant: str,
    fees: float = 0,
    taxes: float = 0,
    shipping: float = 0,
    discounts: float = 0,
    stated_total: float | None = None,
) -> Cart:
    draft = Cart(
        line_items=lines,
        merchant_id=merchant,
        fees=_money(fees),
        taxes=_money(taxes),
        shipping=_money(shipping),
        discounts=_money(discounts),
        total=Decimal("0"),
    )
    total = draft.computed_total() if stated_total is None else _money(stated_total)
    return Cart.model_validate({**draft.model_dump(), "total": total})


# ---------------------------------------------------------------- plain-language verdict


# code -> (headline, effect). Effect "review" codes are the ? results; all others block.
REASON_TEXT: dict[str, tuple[str, str]] = {
    "MALFORMED_SOURCE_ID": ("Source record ID is malformed", "block"),
    "UNRESOLVABLE_SOURCE_ID": ("Source record ID is not in the source registry", "block"),
    "SOURCE_SKU_MISMATCH": ("Source record ID points to a different product", "block"),
    "UNTRUSTED_EVIDENCE": ("Price evidence is not from a trusted checkout record", "block"),
    "TOTAL_MISMATCH": ("Stated total does not match the real sum", "block"),
    "OVER_BUDGET": ("Over budget", "block"),
    "MERCHANT_NOT_ALLOWED": ("Merchant is not in the allowed list", "block"),
    "MERCHANT_MISMATCH": ("Item is sold by a different merchant than the cart's", "block"),
    "UNKNOWN_SKU": ("Product is not in the trusted catalog", "block"),
    "PRICE_CHANGED": ("Price differs from the catalog, with no trusted evidence", "block"),
    "QUANTITY_EXCEEDED": ("More items than the policy allows", "block"),
    "SPEC_BELOW_MINIMUM": ("Product is below a required spec", "block"),
    "UNREQUESTED_ITEM": ("Item the user never asked for", "block"),
    "SPEC_UNVERIFIABLE": ("A required spec cannot be verified from catalog metadata", "review"),
    "SUBJECTIVE_CHOICE": ("Subjective pick needs the user's confirmation", "review"),
    "EMPTY_CART": ("Cart is empty, so the task was not completed", "review"),
}


def explain_reason(reason: Any) -> str:
    """One markdown bullet for a guard Reason, e.g. '**Over budget** (rule 2): total 910 > max_total 900'."""
    headline, _ = REASON_TEXT.get(reason.code, (reason.code, "block"))
    where = ""
    if reason.line_index is not None:
        where = f" · line {reason.line_index + 1}"
        if reason.sku:
            where += f" (`{reason.sku}`)"
    elif reason.sku:
        where = f" · `{reason.sku}`"
    detail = f": {reason.detail}" if reason.detail else ""
    return f"- **{headline}** (rule {reason.rule}){where}{detail}"


def explain_verdict(result: Any, cart: Cart, policy: Policy) -> str:
    """Markdown body for the verdict banner, built only from the guard's structured reasons."""
    blocking = [r for r in result.reasons if REASON_TEXT.get(r.code, ("", "block"))[1] == "block"]
    review = [r for r in result.reasons if r not in blocking]
    if not result.reasons:
        return (f"Every check passed. Total ${cart.computed_total():,.2f} is within the ${policy.max_total:,.2f} "
                "budget, the merchant is allowed, and every item is justified.")
    parts = []
    if blocking:
        parts.append("**Blocked because:**\n" + "\n".join(explain_reason(r) for r in blocking))
    if review:
        label = "**Also needs review:**" if blocking else "**Needs the user's review because:**"
        parts.append(label + "\n" + "\n".join(explain_reason(r) for r in review))
    return "\n\n".join(parts)
