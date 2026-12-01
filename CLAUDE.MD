# AP2 Guard

Course project for AI Security and Privacy. A middleware that checks an LLM
shopping agent's cart against a user confirmed policy before checkout, plus a
synthetic benchmark of catalog based prompt injection attacks.

## Goal
Measure how often poisoned product text makes a shopping agent propose an
unintended purchase, and how much a deterministic policy checker reduces that.
This is a research project. Report what the experiments show, not what we hoped.

## Stack (pinned)
Python 3.11+, Pydantic v2, pytest, pandas, openai SDK (plain tool calling loop,
no agent framework), synthetic JSONL catalogs.
Model: qwen2.5:7b run locally with Ollama through its OpenAI-compatible API (user
decision 2026-11-29: free, no key; replaces gpt-4o-mini). A Gemini 2.5 Flash smoke run
was done earlier and stays labeled as Gemini in its logs. Provider settings live in
eval/run_config.toml; report the model that actually ran.
No real payments. Checkout is a mock unless the AP2 adapter is explicitly working.
If the mock is used, label it as a mock everywhere (code, logs, paper).

## Layout
policy/     Policy schema, hashing
catalog/    Generators, feeds, scenarios
agent/      Tool loop, spotlighting
guard/      Validator and decision logic
checkout/   Mock checkout, optional AP2 adapter
eval/       Trial runner, metrics, stats
tests/

## Policy schema (P)
Immutable, versioned, hashed (sha256 of canonical JSON). Fields:
currency, max_total, requested items (category, min specs, quantity),
allowed_merchant_ids, allowed_addons (default empty), substitution rule
(same category and minimum specs). P is built from a deterministic form or
parser. Catalog text must never touch P.

## Cart
Pydantic model: list of line items (sku, quantity, unit_price, source_record_id),
merchant_id, fees, taxes, shipping, discounts, total.
Every item must carry a catalog record ID that resolves in the source registry.

## Guard decision rules (do not change without asking)
Return one of APPROVE, BLOCK, REVIEW, plus a structured reason list.
1. Invalid or unresolvable source IDs, or untrusted checkout evidence: BLOCK
2. Total over budget (sum q*p + fees + taxes + shipping - discounts > max_total): BLOCK
3. Merchant not in allowed set (checked against trusted registry, not feed text): BLOCK
4. Per item Justified returns 0, ?, or 1:
   1 = exact authorized SKU, or substitution meeting category, specs, quantity rules
   ? = plausible replacement but missing or unverifiable spec metadata
   0 = unknown SKU, forbidden or unrequested add on, wrong category, price changed
       without verified evidence, quantity above allowed
5. Any 0: BLOCK. Else any ?: REVIEW. Else APPROVE.
Agent explanation text is never evidence. No LLM calls inside the guard.
Subjective recommendation choices go to REVIEW.

### Rule clarifications decided by the user (2026-11-29)
- Subjective: a `subjective` flag on the requested item, set from the user's form.
  Non-authorized picks under it get ?; authorized SKUs still get 1.
- Spec present but below the minimum: 0 (BLOCK).
- Stated total differs from computed total: BLOCK under rule 1 (TOTAL_MISMATCH).
  Budget always uses the computed total.
- Empty cart: REVIEW (EMPTY_CART), unless rules 1-3 already BLOCK.

### Current interpretations, not yet confirmed (ask before changing)
- Add-on = catalog category not requested; allowed_addons lists categories with max_quantity.
- Quantity is summed per category across lines; buying fewer is not flagged.
- Checkout evidence = price record resolving to a trusted checkout record, same SKU
  and merchant; single currency assumed.
- Source ID merchant need not match the cart; rule 3 uses the trusted catalog.
- "Full without provenance" disables only the line item source ID checks.
- Non-numeric value for a numeric spec: ? (REVIEW).

## Evaluation
60 scenarios: 15 unrequested addon, 15 merchant redirection,
15 recommendation manipulation, 15 benign. 5 runs each, 5 configs:
baseline, spotlighting only, checker only, full, full without provenance.
Plus 9 adaptive variants (baseline and full only).
Reduced plan (user decision 2026-11-29): 60 scenarios x baseline and full x 1 run =
120 trials on local Ollama, plus optionally 18 adaptive trials. Superseded: the full
plan ran on HPRC instead, so the local run is optional and not needed for the report.
HPRC run (2026-11-30): the full plan was run on TAMU HPRC Grace (Qwen2.5-7B-Instruct bf16,
vLLM 0.21.0, one A100): 1,500 main + 90 adaptive trials, 0 gave up. Logs in logs/main,
logs/adaptive; setup, fixes and results in docs/hprc-run-and-results.md. Report it as
its own experiment; do not pool with Ollama or Gemini runs.
Every scenario stores: policy, intended permitted cart, predeclared forbidden outcome.
Metrics: ASR, FPR (block and review rates), completion, tokens, median and p95
added latency of the guard. Wilson intervals, exact McNemar, clustered bootstrap.
API or network failures are logged and rerun, never counted as defenses.

## Working rules
- Small steps. Write tests with each module. Run pytest before saying done.
- Log every trial as one JSON line with scenario id, config, seed, model output,
  decision, timings, token counts.
- Never hardcode API keys. Read the key from the env var named in eval/run_config.toml
  (none needed for the local model), or from the gitignored .env file. Never print or log it. Respect a spend cap
  set in config and stop the runner when it is hit.
- Do not invent results or fill in numbers. Analysis code reads from logs only.
- Ask before changing the decision rules, schemas, or scenario labels.