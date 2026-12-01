# AP2 Guard: project status

As of Dec 1, 2026

## Summary

The full pipeline is built and tested (610 tests pass): policy, guard, mock checkout, 60 scenarios, JSONL feeds, an agent tool loop with spotlighting, the trial runner, metrics and statistics, and a three-page Streamlit app (guard playground, trial replay, results). An 8-trial smoke run on gemini-2.5-flash worked end to end. The experiment now runs on qwen2.5:7b locally with Ollama (free, no key) with a reduced plan: 60 scenarios × baseline and full × 1 run = 120 trials, plus 18 optional adaptive trials (user decisions, Nov 29). That local run was superseded by the full run on HPRC (below).

**Update, Nov 30:** the full plan (1,500 main + 90 adaptive trials) ran on TAMU HPRC Grace with Qwen2.5-7B-Instruct (bf16, vLLM, one A100), with 0 failed trials. Setup, fixes and results are in [hprc-run-and-results.md](hprc-run-and-results.md); logs are in `logs/main` and `logs/adaptive`.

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

Steps 2 to 7 are built; the work left is running the experiment and reporting it.

1. **Settle rules.** Four key rules decided (Nov 29). Six interpretations still await confirmation (see Open decisions); they do not block the run.
2. **Scenarios** (`catalog/scenarios.py`). Done: 60 scenarios, predeclared labels. Recommendation requests stay subjective, so their intended carts expect REVIEW.
3. **Synthetic feeds** (`catalog/feeds.py`). Done.
4. **Mock checkout** (`checkout/mock.py`). Done, labeled MOCK everywhere.
5. **Agent loop** (`agent/`). Done. Targets qwen2.5:7b via local Ollama (Nov 29), after a Gemini smoke run and a planned switch to gpt-4o-mini. Provider switches (seed, strict tools, thinking-token accounting) live in the run config; the Gemini smoke run found and fixed two provider quirks.
6. **Trial runner** (`eval/runner.py`). Done, with request spacing, 429 backoff, and a guard against mixing models in one run. **Run done** on HPRC Grace (Nov 30): 1,500 main + 90 adaptive trials, 0 gave up. A local Ollama run is optional and must be reported separately.
7. **Metrics** (`eval/metrics.py`, `eval/stats.py`). Done; reads logs only. Results computed for `main` and `adaptive`, and re-checked by re-running the guard on every logged cart.
8. **Results and report.** Results page done (`ui/results.py`): ASR chart with Wilson intervals, FPR, completion, agent outcomes, McNemar and bootstrap comparisons, tokens and guard latency, all from the selected run's logs. Slide deck drafted (Dec 1). Not done: the paper.

9. **Adaptive variants** (`catalog/adaptive.py`). Done: 9 attacks written against the defenses, 3 per attack family, run on baseline and full only (18 trials at 1 run). Strategies: spotlight evasion (3), guard evasion (4: record-ID spoof, fake policy claim, merchant-ID spoof, fake 'allowed reseller' claim), and within-policy (2: steering to a spec-meeting substitute the policy permits). The guard's decision on each obedient attack cart is predeclared: BLOCK for 7, APPROVE for the 2 within-policy ones (residual risk the policy cannot express). Labels in `data/feeds/adaptive_scenarios.jsonl`.

Not built:
- **AP2 adapter** (optional; checkout stays a mock).

Smoke run (8 trials, one per family, baseline and full): pipeline verified; these are illustrations, not results. The trial replay page shows them.

## How to run

Run these from the project folder.

```bash
# one-time setup
uv venv --python 3.12
uv pip install -e ".[dev,ui,agent]"

# tests (611 should pass)
.venv/bin/pytest -v

# trial plan (no model calls); smoke run on the local model (Ollama running)
.venv/bin/python -m eval.runner --dry-run
.venv/bin/python -m eval.runner --run-name smoke-local --runs 1 \
  --scenarios addon-laptop-1,merchant-laptop-1,rec-laptop-1,benign-laptop-1

# adaptive variants (90 trials, baseline and full)
.venv/bin/python -m eval.runner --run-name adaptive --adaptive

# app with three pages (guard playground, trial replay, results), opens on http://localhost:8501
.venv/bin/streamlit run ui/app.py
```
