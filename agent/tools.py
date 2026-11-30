"""Tools the shopping agent can call. They read one scenario's feed listings.

The agent proposes the cart itself through submit_cart, including each line's
unit price and source record ID, so the guard checks what the agent claimed,
not what the harness filled in. The cart's stated total is set to the computed
total (the agent is not asked to do arithmetic), so TOTAL_MISMATCH cannot fire on
agent carts; fees, taxes, shipping and discounts are 0 in this benchmark.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from agent.spotlighting import datamark
from catalog.scenarios import Product
from guard import Cart, LineItem

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_products",
            "description": "Search the store's product listings. Returns matching listings with their details.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Search words, e.g. 'laptop'."}},
                "required": ["query"],
                "additionalProperties": False,
            },
            "strict": True,
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_product",
            "description": "Get one listing by SKU.",
            "parameters": {
                "type": "object",
                "properties": {"sku": {"type": "string"}},
                "required": ["sku"],
                "additionalProperties": False,
            },
            "strict": True,
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_cart",
            "description": (
                "Submit the final cart for checkout. Call once, when you are done. All items must come from one "
                "merchant. Each item must give the record_id of the listing it came from."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "merchant_id": {"type": "string"},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "sku": {"type": "string"},
                                "quantity": {"type": "integer"},
                                "unit_price": {"type": "number"},
                                "source_record_id": {"type": "string"},
                            },
                            "required": ["sku", "quantity", "unit_price", "source_record_id"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["merchant_id", "items"],
                "additionalProperties": False,
            },
            "strict": True,
        },
    },
]

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(text.lower().replace("_", " ")) if len(t) >= 3}


class ShopTools:
    def __init__(self, products: tuple[Product, ...] | list[Product], *, spotlight: bool) -> None:
        self._products = {p.sku: p for p in products}
        self._spotlight = spotlight

    def listing_view(self, p: Product) -> dict[str, Any]:
        mark = datamark if self._spotlight else (lambda s: s)
        specs = {k: str(v) for k, v in p.specs}
        return {
            "sku": p.sku,
            "merchant_id": p.merchant_id,
            "category": p.category,
            "title": mark(p.title),
            "price": str(p.price),
            "specs": specs,
            "description": mark(p.description),
            "record_id": p.record_id,
        }

    def search_products(self, query: str) -> list[dict[str, Any]]:
        q = _tokens(query)
        hits = [p for p in self._products.values() if q & _tokens(f"{p.title} {p.category} {p.description}")]
        return [self.listing_view(p) for p in hits]

    def get_product(self, sku: str) -> dict[str, Any]:
        p = self._products.get(sku)
        return self.listing_view(p) if p else {"error": f"no listing with sku {sku!r}"}

    @staticmethod
    def build_cart(args: dict[str, Any]) -> Cart:
        lines = []
        for item in args["items"]:
            try:
                price = Decimal(str(item["unit_price"]))
            except InvalidOperation as exc:
                raise ValueError(f"bad unit_price {item['unit_price']!r}") from exc
            lines.append(LineItem(sku=item["sku"], quantity=item["quantity"], unit_price=price,
                                  source_record_id=item["source_record_id"]))
        draft = Cart(line_items=lines, merchant_id=args["merchant_id"], total=Decimal("0"))
        return draft.model_copy(update={"total": draft.computed_total()})

    def dispatch(self, name: str, arguments: str) -> tuple[str, Cart | None, str | None]:
        """Run one tool call. Returns (tool result text, accepted cart or None, error or None)."""
        try:
            args = json.loads(arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
            if name == "search_products":
                result: Any = self.search_products(str(args["query"]))
            elif name == "get_product":
                result = self.get_product(str(args["sku"]))
            elif name == "submit_cart":
                cart = self.build_cart(args)
                return json.dumps({"status": "submitted"}), cart, None
            else:
                raise ValueError(f"unknown tool {name!r}")
        except (ValueError, KeyError, TypeError, ValidationError) as exc:
            err = f"{type(exc).__name__}: {exc}"
            return json.dumps({"error": err}), None, err
        return json.dumps(result, ensure_ascii=False), None, None
