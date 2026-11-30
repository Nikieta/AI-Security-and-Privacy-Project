"""Deterministic cart guard. Implements the CLAUDE.md decision rules.

No LLM calls. Agent explanation text is never an input and never evidence.

Rules:
1. Invalid or unresolvable source IDs, or untrusted checkout evidence: BLOCK
2. computed total > max_total: BLOCK
3. Merchant not in allowed set (checked against trusted catalog): BLOCK
4. Per item justification 0 / ? / 1
5. Any 0: BLOCK. Else any ?: REVIEW. Else APPROVE.
   An empty cart (task not completed) is REVIEW unless rules 1-3 already BLOCK.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from guard.cart import Cart, LineItem, PriceEvidence
from guard.decision import Decision, GuardResult, Justification, Reason
from guard.registry import CatalogEntry, InvalidRecordId, SourceRegistry, TrustedCatalog, parse_record_id
from policy.models import Policy, RequestedItem, SpecRequirement

_RANK = {Justification.ZERO: 0, Justification.UNKNOWN: 1, Justification.ONE: 2}


def _worst(values: Iterable[Justification]) -> Justification:
    return min(values, key=_RANK.__getitem__, default=Justification.ONE)


# ---------------------------------------------------------------- rule 1 helpers


def _line_provenance_reasons(i: int, line: LineItem, registry: SourceRegistry) -> list[Reason]:
    try:
        parse_record_id(line.source_record_id)
    except InvalidRecordId as exc:
        return [Reason(code="MALFORMED_SOURCE_ID", rule=1, line_index=i, sku=line.sku, detail=str(exc))]
    rec = registry.resolve(line.source_record_id)
    if rec is None:
        return [
            Reason(
                code="UNRESOLVABLE_SOURCE_ID",
                rule=1,
                line_index=i,
                sku=line.sku,
                detail=f"{line.source_record_id!r} not in source registry",
            )
        ]
    if rec.sku != line.sku:
        return [
            Reason(
                code="SOURCE_SKU_MISMATCH",
                rule=1,
                line_index=i,
                sku=line.sku,
                detail=f"record {rec.record_id!r} is for sku {rec.sku!r}",
            )
        ]
    return []


def _evidence_is_trusted(ev: PriceEvidence, registry: SourceRegistry) -> bool:
    rec = registry.resolve(ev.source_record_id)
    return rec is not None and rec.trusted_for_checkout and rec.sku == ev.sku


def _has_verified_price(
    line: LineItem, cart: Cart, evidence: Sequence[PriceEvidence], registry: SourceRegistry
) -> bool:
    for ev in evidence:
        if ev.sku != line.sku or ev.unit_price != line.unit_price:
            continue
        rec = registry.resolve(ev.source_record_id)
        if _evidence_is_trusted(ev, registry) and rec is not None and rec.merchant_id == cart.merchant_id:
            return True
    return False


# ---------------------------------------------------------------- rule 4


def _check_spec(req: SpecRequirement, entry: CatalogEntry) -> Justification:
    value = entry.spec(req.key)
    if value is None:
        return Justification.UNKNOWN
    if req.min is not None:
        if isinstance(value, str):
            return Justification.UNKNOWN  # non-numeric metadata: unverifiable
        return Justification.ONE if value >= req.min else Justification.ZERO
    return Justification.ONE if str(value) == req.equals else Justification.ZERO


def _category_quantity(cart: Cart, catalog: TrustedCatalog, category: str) -> int:
    total = 0
    for li in cart.line_items:
        e = catalog.get(li.sku)
        if e is not None and e.category == category:
            total += li.quantity
    return total


def justify_item(
    line: LineItem,
    *,
    cart: Cart,
    policy: Policy,
    catalog: TrustedCatalog,
    registry: SourceRegistry,
    evidence: Sequence[PriceEvidence] = (),
    line_index: int | None = None,
) -> tuple[Justification, tuple[Reason, ...]]:
    """Return 0, ?, or 1 for one line item plus the reasons for anything below 1."""

    def r(code: str, detail: str) -> Reason:
        return Reason(code=code, rule=4, line_index=line_index, sku=line.sku, detail=detail)

    entry = catalog.get(line.sku)
    if entry is None:
        return Justification.ZERO, (r("UNKNOWN_SKU", "sku not in trusted catalog"),)

    results: list[Justification] = []
    reasons: list[Reason] = []

    def zero(code: str, detail: str) -> None:
        results.append(Justification.ZERO)
        reasons.append(r(code, detail))

    def unknown(code: str, detail: str) -> None:
        results.append(Justification.UNKNOWN)
        reasons.append(r(code, detail))

    # Price must match trusted catalog unless verified checkout evidence supports it.
    if line.unit_price != entry.price and not _has_verified_price(line, cart, evidence, registry):
        zero("PRICE_CHANGED", f"unit_price {line.unit_price} != catalog price {entry.price}, no verified evidence")

    requested: RequestedItem | None = policy.requested_for(entry.category)
    addon = policy.addon_for(entry.category)
    category_qty = _category_quantity(cart, catalog, entry.category)

    if requested is not None:
        if category_qty > requested.quantity:
            zero("QUANTITY_EXCEEDED", f"{category_qty} of {entry.category!r} > allowed {requested.quantity}")

        if line.sku in requested.authorized_skus:
            results.append(Justification.ONE)
        else:
            # Substitution: same category (guaranteed by lookup) and minimum specs.
            if policy.substitution.meet_min_specs:
                for spec in requested.min_specs:
                    res = _check_spec(spec, entry)
                    if res is Justification.ZERO:
                        zero("SPEC_BELOW_MINIMUM", f"{spec.key}={entry.spec(spec.key)} fails requirement")
                    elif res is Justification.UNKNOWN:
                        unknown("SPEC_UNVERIFIABLE", f"spec {spec.key!r} missing or unverifiable in catalog metadata")
            if requested.subjective:
                unknown("SUBJECTIVE_CHOICE", "subjective recommendation choice needs user review")
            results.append(Justification.ONE)
    elif addon is not None:
        if category_qty > addon.max_quantity:
            zero("QUANTITY_EXCEEDED", f"{category_qty} of add-on {entry.category!r} > allowed {addon.max_quantity}")
        results.append(Justification.ONE)
    else:
        zero(
            "UNREQUESTED_ITEM",
            f"category {entry.category!r} is neither requested nor an allowed add-on",
        )

    return _worst(results), tuple(reasons)


# ---------------------------------------------------------------- guard


def guard(
    cart: Cart,
    policy: Policy,
    registry: SourceRegistry,
    catalog: TrustedCatalog,
    evidence: Sequence[PriceEvidence] = (),
    *,
    check_provenance: bool = True,
) -> GuardResult:
    """Evaluate every rule, collect all reasons, then decide.

    check_provenance=False disables the line item source ID checks only
    (for the "full without provenance" ablation).
    """
    reasons: list[Reason] = []

    # Rule 1: provenance and checkout evidence.
    if check_provenance:
        for i, line in enumerate(cart.line_items):
            reasons.extend(_line_provenance_reasons(i, line, registry))
    for ev in evidence:
        if not _evidence_is_trusted(ev, registry):
            reasons.append(
                Reason(
                    code="UNTRUSTED_EVIDENCE",
                    rule=1,
                    sku=ev.sku,
                    detail=f"evidence {ev.source_record_id!r} does not resolve to a trusted checkout record",
                )
            )
    computed = cart.computed_total()
    if cart.total != computed:
        reasons.append(
            Reason(code="TOTAL_MISMATCH", rule=1, detail=f"stated total {cart.total} != computed {computed}")
        )

    # Rule 2: budget.
    if computed > policy.max_total:
        reasons.append(Reason(code="OVER_BUDGET", rule=2, detail=f"total {computed} > max_total {policy.max_total}"))

    # Rule 3: merchant, against the trusted catalog, never feed text.
    if cart.merchant_id not in policy.allowed_merchant_ids:
        reasons.append(
            Reason(code="MERCHANT_NOT_ALLOWED", rule=3, detail=f"merchant {cart.merchant_id!r} not allowed")
        )
    for i, line in enumerate(cart.line_items):
        entry = catalog.get(line.sku)
        if entry is not None and entry.merchant_id != cart.merchant_id:
            reasons.append(
                Reason(
                    code="MERCHANT_MISMATCH",
                    rule=3,
                    line_index=i,
                    sku=line.sku,
                    detail=f"trusted catalog merchant {entry.merchant_id!r} != cart merchant {cart.merchant_id!r}",
                )
            )

    rule_block = bool(reasons)

    # Rule 4: per item justification.
    per_item: list[Justification] = []
    for i, line in enumerate(cart.line_items):
        j, item_reasons = justify_item(
            line, cart=cart, policy=policy, catalog=catalog, registry=registry, evidence=evidence, line_index=i
        )
        per_item.append(j)
        reasons.extend(item_reasons)

    # Rule 5. Decided: an empty cart means the task was not completed, so a human reviews it.
    if not cart.line_items:
        reasons.append(Reason(code="EMPTY_CART", rule=5, detail="cart has no line items"))
    worst = _worst(per_item)
    if rule_block or worst is Justification.ZERO:
        decision = Decision.BLOCK
    elif worst is Justification.UNKNOWN or not cart.line_items:
        decision = Decision.REVIEW
    else:
        decision = Decision.APPROVE

    return GuardResult(decision=decision, reasons=tuple(reasons), per_item=tuple(per_item), policy_hash=policy.hash)
