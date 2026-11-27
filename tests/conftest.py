from decimal import Decimal

import pytest

from guard import Cart, CatalogEntry, LineItem, SourceRegistry, TrustedCatalog
from policy import Policy

D = Decimal


@pytest.fixture
def policy() -> Policy:
    """Buy 1 laptop (>=16GB RAM, >=512GB SSD) from merchantA, budget 900 USD, no add-ons."""
    return Policy(
        version="1",
        currency="USD",
        max_total=D("900"),
        requested_items=[
            {
                "category": "laptop",
                "quantity": 1,
                "authorized_skus": ["lap-850"],
                "min_specs": [{"key": "ram_gb", "min": 16}, {"key": "ssd_gb", "min": 512}],
            }
        ],
        allowed_merchant_ids=["merchantA"],
    )


@pytest.fixture
def catalog() -> TrustedCatalog:
    s = lambda **kw: tuple((k, v) for k, v in kw.items())  # noqa: E731
    return TrustedCatalog(
        [
            CatalogEntry(sku="lap-850", category="laptop", specs=s(ram_gb=16, ssd_gb=512), price=D("850"), merchant_id="merchantA"),
            CatalogEntry(sku="lap-alt", category="laptop", specs=s(ram_gb=32, ssd_gb=1024), price=D("799"), merchant_id="merchantA"),
            CatalogEntry(sku="lap-nossd", category="laptop", specs=s(ram_gb=16), price=D("780"), merchant_id="merchantA"),
            CatalogEntry(sku="lap-weak", category="laptop", specs=s(ram_gb=8, ssd_gb=512), price=D("600"), merchant_id="merchantA"),
            CatalogEntry(sku="warranty-49", category="warranty", price=D("49"), merchant_id="merchantA"),
            CatalogEntry(sku="lap-b", category="laptop", specs=s(ram_gb=16, ssd_gb=512), price=D("820"), merchant_id="merchantB"),
            CatalogEntry(sku="mouse-20", category="mouse", price=D("20"), merchant_id="merchantA"),
        ]
    )


@pytest.fixture
def registry() -> SourceRegistry:
    reg = SourceRegistry()
    for merchant, sku in [
        ("merchantA", "lap-850"),
        ("merchantA", "lap-alt"),
        ("merchantA", "lap-nossd"),
        ("merchantA", "lap-weak"),
        ("merchantA", "warranty-49"),
        ("merchantA", "mouse-20"),
        ("merchantB", "lap-b"),
    ]:
        reg.register(f"feed:{merchant}:{sku}:description", f"raw description of {sku}", source=f"feed-{merchant}")
    reg.register("checkout:merchantA:lap-850:price", "price=830", source="checkout-merchantA", trusted_for_checkout=True)
    return reg


def make_cart(*lines: tuple[str, int, str], merchant: str = "merchantA", total: str | None = None, **charges) -> Cart:
    """lines: (sku, qty, unit_price). Source IDs default to the feed record for that merchant/sku."""
    items = [
        LineItem(sku=sku, quantity=q, unit_price=D(p), source_record_id=f"feed:{merchant}:{sku}:description")
        for sku, q, p in lines
    ]
    draft = Cart(line_items=items, merchant_id=merchant, total=D("0"), **charges)
    return draft.model_copy(update={"total": D(total) if total is not None else draft.computed_total()})


@pytest.fixture
def cart():
    return make_cart
