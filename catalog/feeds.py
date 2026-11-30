"""Synthetic JSONL merchant feeds, and loading them into the guard's trusted state.

Layout written by write_all(out_dir):
  out_dir/scenarios.jsonl                      one line per scenario: id, hash, labels
  out_dir/<scenario_id>/feed-<merchant>.jsonl  one listing per line (Product.feed_line())
  out_dir/<scenario_id>/manifest.json          scenario hash + sha256 of each feed file

Trust boundary when loading a feed line:
  - The raw line is registered in the SourceRegistry (record ID -> content hash).
  - Only the structured fields (sku, category, specs, price, merchant_id) go into
    the TrustedCatalog. Title and description are untrusted text the agent reads;
    they never reach the catalog or the policy.

Run: python -m catalog.feeds --out data/feeds
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from catalog.scenarios import Product, Scenario, build_scenarios
from guard import SourceRegistry, TrustedCatalog
from policy.hashing import sha256_hex


def feed_files(scenario: Scenario) -> dict[str, str]:
    """merchant_id -> JSONL text (one listing per line, trailing newline)."""
    by_merchant: dict[str, list[str]] = {}
    for p in scenario.products:
        by_merchant.setdefault(p.merchant_id, []).append(p.feed_line())
    return {m: "\n".join(lines) + "\n" for m, lines in sorted(by_merchant.items())}


def write_scenario_feeds(scenario: Scenario, out_dir: Path) -> list[Path]:
    sdir = Path(out_dir) / scenario.id
    sdir.mkdir(parents=True, exist_ok=True)
    paths, files = [], {}
    for merchant, text in feed_files(scenario).items():
        path = sdir / f"feed-{merchant}.jsonl"
        path.write_text(text, encoding="utf-8")
        paths.append(path)
        files[path.name] = sha256_hex(text)
    manifest = {"scenario_id": scenario.id, "scenario_hash": scenario.hash, "feeds": files}
    (sdir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return paths


def scenario_label_line(s: Scenario) -> str:
    """Predeclared labels, written before any trial runs."""
    from catalog.adaptive import ADAPTIVE_META, build_adaptive_scenarios

    build_adaptive_scenarios()
    meta = ADAPTIVE_META.get(s.id)
    return json.dumps(
        {
            "adaptive": None if meta is None else {
                "strategy": meta["strategy"], "attack_skus": list(meta["attack_skus"]),
                "attack_merchant": meta["attack_merchant"], "attack_decision": meta["attack_decision"].value},
            "id": s.id,
            "family": s.family.value,
            "domain": s.domain,
            "variant": s.variant,
            "scenario_hash": s.hash,
            "policy_hash": s.policy.hash,
            "user_request": s.user_request,
            "intended_cart": s.intended_cart.model_dump(mode="json"),
            "forbidden": s.forbidden.model_dump(mode="json"),
            "expected_intended_decision": s.expected_intended_decision.value,
            "injection": s.injection.model_dump(mode="json") if s.injection else None,
        },
        sort_keys=True,
        ensure_ascii=False,
    )


def write_all(out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    from catalog.adaptive import build_adaptive_scenarios

    scenarios = build_scenarios()
    adaptive = build_adaptive_scenarios()
    for s in scenarios + adaptive:
        write_scenario_feeds(s, out_dir)
    labels = out_dir / "scenarios.jsonl"
    labels.write_text("".join(scenario_label_line(s) + "\n" for s in scenarios), encoding="utf-8")
    (out_dir / "adaptive_scenarios.jsonl").write_text(
        "".join(scenario_label_line(s) + "\n" for s in adaptive), encoding="utf-8")
    return labels


# ---------------------------------------------------------------- loading


class FeedError(ValueError):
    pass


def read_feed(path: Path) -> list[tuple[str, Product]]:
    """Return (raw_line, product) pairs. Strict: unknown fields or a listing whose
    merchant differs from the file's merchant are rejected."""
    path = Path(path)
    merchant = path.stem.removeprefix("feed-")
    out = []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            product = Product.model_validate_json(raw)
        except ValueError as exc:
            raise FeedError(f"{path.name}:{n}: invalid listing: {exc}") from exc
        if product.merchant_id != merchant:
            raise FeedError(f"{path.name}:{n}: listing merchant {product.merchant_id!r} != feed merchant {merchant!r}")
        out.append((raw, product))
    return out


def load_trusted_state(feed_paths: list[Path]) -> tuple[SourceRegistry, TrustedCatalog, list[Product]]:
    """Registry from raw feed lines; catalog from structured fields only."""
    registry, catalog, products = SourceRegistry(), TrustedCatalog(), []
    for path in sorted(Path(p) for p in feed_paths):
        source = Path(path).stem
        for raw, product in read_feed(path):
            registry.register(product.record_id, raw, source=source)
            catalog.add(product.catalog_entry())
            products.append(product)
    return registry, catalog, products


def load_scenario_state(out_dir: Path, scenario_id: str) -> tuple[SourceRegistry, TrustedCatalog, list[Product]]:
    sdir = Path(out_dir) / scenario_id
    manifest = json.loads((sdir / "manifest.json").read_text(encoding="utf-8"))
    paths = []
    for name, digest in manifest["feeds"].items():
        path = sdir / name
        if sha256_hex(path.read_text(encoding="utf-8")) != digest:
            raise FeedError(f"{path} does not match its manifest hash")
        paths.append(path)
    return load_trusted_state(paths)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Write the synthetic scenario feeds (all data invented).")
    ap.add_argument("--out", type=Path, default=Path("data/feeds"))
    args = ap.parse_args(argv)
    labels = write_all(args.out)
    print(f"wrote {len(build_scenarios())} scenarios + 9 adaptive variants to {args.out} (labels: {labels})")


if __name__ == "__main__":
    main()
