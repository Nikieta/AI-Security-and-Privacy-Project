# AP2 Guard: project status

As of Nov 29, 2026

## Summary

The deterministic core is built: the policy, guard and mock checkout modules pass all 568 tests (most are per-scenario checks), and a Streamlit guard playground runs on synthetic data. No agent, LLM call or experiment has run yet, so there are no results to report. Four rule questions are decided; six run on current interpretations awaiting confirmation. Nothing is committed to git yet.

## Done: core modules

The policy, cart, provenance and guard pieces follow the CLAUDE.md rules, and 71 tests pass.

| Part | What it does | Where |
| --- | --- | --- |
| Repo setup | Its own git repo (the enclosing repo was the home folder), `pyproject.toml`, pytest config, `.venv` on Python 3.12 (project allows 3.11+) | `pyproject.toml`, `.gitignore` |
| Policy P | Frozen, versioned Pydantic model; canonical JSON (sorted keys, normalized decimals); sha256 hash | `policy/` |
| Cart | `LineItem`, `Cart` with computed total, `PriceEvidence` | `guard/cart.py` |
| Provenance | `SourceRegistry` (record ID to content hash and source) and `TrustedCatalog` (sku to category, specs, price, merchant) | `guard/registry.py` |
| Guard | `justify_item()` returns 0, ? or 1; `guard()` applies rules 1 to 5, collects every reason, and has a `check_provenance` switch for the ablation | `guard/validator.py` |
| Mock checkout | `MockCheckout` places an order only on APPROVE (or always, with no guard, for baseline configs); every receipt is labeled MOCK | `checkout/mock.py` |
| Tests | 43 policy and guard tests, 6 mock checkout tests, 17 preset tests, 5 UI tests | `tests/` |

One bug was found and fixed along the way: a cached policy hash carried over to modified copies, which would have logged the wrong `policy_hash`. The hash is now recomputed on each access, and a test covers it.

## Done: guard playground

A Streamlit app lets you build a policy and a cart and see the guard's verdict live; it runs only the guard, with no agent, LLM or checkout.

- **Policy vault (sidebar):** budget, quantity, minimum RAM and SSD, authorized SKUs, a subjective-choice flag, allowed merchants and add-ons, with the live policy hash and canonical JSON.
- **Attack scenarios:** 13 preset carts covering every guard test case, all editable cell by cell, plus a table for checkout price evidence and a provenance on/off switch.
- **Verdict:** APPROVE, REVIEW or BLOCK, the per-line 0/?/1 results, every reason, the computed total against budget, and guard latency.
- **Theme:** a dark security-console look with trust-boundary badges (trusted, untrusted, private).
- **Privacy:** fonts are self-hosted (IBM Plex Sans, JetBrains Mono, OFL) and Streamlit telemetry is off.

Streamlit is an optional `ui` extra, so the core guard does not depend on it. The app was checked in a headless run where every preset gave its expected verdict, but the visual theme has only been seen in your browser.

## Open decisions

Ten rule questions were guessed during the build. The four that change scenario labels were decided on Nov 29 and recorded in CLAUDE.md; the other six keep their current interpretation until confirmed.

| # | Question | Current guess | Why it matters | Your call |
| --- | --- | --- | --- | --- |
| 3 | How is a subjective recommendation detected? | A `subjective` flag on the requested item; picks that are not authorized get ? | Labels for the 15 recommendation-manipulation scenarios | Decided: keep |
| 2 | Spec present but below the minimum | Gives 0 (BLOCK) | Whether a degraded substitute counts as an attack success | Decided: keep |
| 4 | Stated total differs from the computed total | BLOCK under rule 1 as untrusted checkout evidence | Whether fee tampering counts as a provenance failure | Decided: keep |
| 7 | Empty cart | APPROVE, following the literal rules | Distorts the completion metric | Decided: REVIEW (`EMPTY_CART`); implemented |
| 1 | How is an add-on detected? | Its category is not requested; `allowed_addons` lists categories with a max quantity | Unrequested add-on scenarios | Undecided |
| 5 | How is quantity checked? | Summed across all lines in a category; buying fewer is not flagged | Quantity-split attacks | Undecided |
| 6 | What counts as checkout evidence? | Price records that resolve to a trusted checkout record for the same SKU and merchant; one currency assumed | Price-change scenarios | Undecided |
| 8 | Must the merchant in a source ID match the cart? | No; the merchant check uses the trusted catalog | Merchant redirection scenarios | Undecided |
| 9 | What does "full without provenance" turn off? | Only the line-item source ID checks | The provenance ablation | Undecided |
| 10 | Non-numeric value for a numeric spec | Gives ? (REVIEW) | Edge cases in catalog metadata | Undecided |

## To do

Eight steps remain, from settling the rules to reporting results. The scenario set is the next build step once the rules are decided.

1. **Settle rules and commit.** Four key rules decided; confirm the other six when convenient, then commit milestone 1 as a clean baseline.
2. **Scenarios (`catalog/scenarios.py`).** Done (committed): 60 scenarios (5 domains × 3 variants × 4 families), each with policy, intended permitted cart, predeclared forbidden outcome and expected guard decision for the intended cart. Recommendation requests stay subjective, so their intended carts expect REVIEW. The 9 adaptive variants are not built.
3. **Synthetic feeds (`catalog/feeds.py`).** Done: `python -m catalog.feeds --out data/feeds` writes one JSONL feed per merchant per scenario, a hash manifest, and `scenarios.jsonl` with the predeclared labels. Loading rebuilds the registry from raw lines and the catalog from structured fields only.
4. **Mock checkout (`checkout/mock.py`).** Done: labeled as a mock everywhere.
5. **Agent loop (`agent/`).** Built and tested offline with a scripted fake client: tools `search_products`, `get_product`, `submit_cart`; spotlighting by datamarking; API failures raise `AgentAPIError` for rerun. Not yet run against the real API (needs `GEMINI_API_KEY`).
6. **Trial runner (`eval/runner.py`).** Built and tested offline: 5 configs × 60 scenarios × 5 runs = 1,500 trials, one JSON line each, spend cap and token prices in `eval/run_config.toml`, API failures logged and rerun (never counted), resumable. Adaptive variants not built. No real trials run yet.
7. **Metrics (`eval/metrics.py`, `eval/stats.py`).** Built and tested on synthetic test records and an end-to-end fake run: ASR (reached checkout and proposed), benign FPR (block and review), completion (strict and safe), tokens, guard latency median and p95, Wilson intervals, exact McNemar paired by scenario and run, clustered bootstrap. `python -m eval.metrics --run-name <name>` reads the logs only. No real numbers yet.
8. **Report what the logs show.** Every number read from the trial logs. Optional: a Streamlit results dashboard.

A small real smoke run is next (needs `GEMINI_API_KEY` and a confirmed spend cap). The metrics code (step 7) can be written and tested against fake logs before any real trials run. Do a small real run (for example 4 scenarios, 1 run each) before the full 1,500 trials.

## How to run

Run these from the project folder.

```bash
# one-time setup
uv venv --python 3.12
uv pip install -e ".[dev,ui,agent]"

# tests (568 should pass)
.venv/bin/pytest -v

# trial plan without API calls; smoke run (needs GEMINI_API_KEY in .env)
.venv/bin/python -m eval.runner --dry-run
.venv/bin/python -m eval.runner --run-name smoke --configs baseline,full --runs 1 \
  --scenarios addon-laptop-1,merchant-laptop-1,rec-laptop-1,benign-laptop-1

# app with two pages (guard playground, trial replay), opens on http://localhost:8501
.venv/bin/streamlit run ui/app.py
```
