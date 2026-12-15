# Gateway Field Kit

An FDE deployment kit for an enterprise AI gateway rollout, built for a Forward Deployed Engineer application to LiteLLM. It demonstrates the deployment pattern a field engineer ships at a gateway company: one OpenAI-compatible request shape routed across providers by config, per-customer virtual keys with budgets and a spend ledger, automatic failover when a provider goes down, and a deterministic gate on the traffic, all wrapped in the lifecycle surface (runbook, per-customer reporting, frozen eval) that makes a rollout provable to a customer.

Live demo: https://mandy8639.github.io/gateway-field-kit/

## Honest scope

Read this before the numbers.

- Every provider and every customer in this kit is simulated. The providers (Atlas, Beacon, Cobalt) are fictional stand-ins with deterministic, hash-derived completions. There are no real provider API keys and no live model calls anywhere in the code or the eval path.
- Prices are stated reference prices for the simulated models (see the table below), chosen to look like published per-token prices. They are not live billing, and no real money moves.
- Token counting is the kit's own documented tokenizer: one token per whitespace-separated word, plus 3 tokens of overhead per chat message. It is not any real provider's tokenizer.
- Time is a logical clock that only moves when the operator advances it, so rate-limit behavior is deterministic and the eval is reproducible. A production gateway would use wall-clock time.
- PII detection is pattern-based (email, phone, SSN-style, card-style regular expressions). It will miss obfuscated PII and can false-positive on lookalike strings. A held request still contains its PII when an operator approves it; approval is a human accountability step, not a redaction step.
- This kit is a deployment-pattern prototype that sits next to LiteLLM's gateway concept. It is not a fork of LiteLLM, does not use LiteLLM code, and does not claim LiteLLM's scale or production hardening.

## What it does

1. One request shape, routed by config. Applications send a chat-completions-style request naming a logical model. The model map in data/config.json routes it to a provider model. Switching providers is a config edit, not a code change (a test proves this by remapping a model and watching the route change).
2. Virtual keys with budgets. Each key belongs to a customer and a team and carries an allowed-model list, a spend budget, and a per-minute rate limit. The spend ledger records the cost of every completed request per key, per team, and per model. Blocked, held, and failed requests are never charged.
3. Fallbacks. When the mapped provider is down (a simulated outage switch), the request fails over to the configured fallback for that model, the failover is logged with its reason, and the ledger charges the serving provider's actual prices. When every provider for a model is down, the gateway returns an honest provider_unavailable error. It never fabricates a completion.
4. A deterministic gate. Following the Reliable Gate pattern, no model sits in the decision path. Rules run in a fixed order: unknown key, unknown model, model allowlist, PII hold, budget, rate limit. The budget check prices each request at its worst case (a full max_tokens completion on the most expensive configured route), so a request the gate admits can never complete over budget, even after a failover to a pricier provider. PII prompts are held for operator review, not sent and not charged, until an operator approves or rejects the hold.
5. The FDE surface. A deployment runbook (discovery, proof of concept, production rollout, optimization) ships as data in the config and renders in the dashboard. Per-customer and per-key reports cover spend, gate decisions, routing events, and holds, and every report view is filtered to the requesting key's own customer by construction.

## Simulated providers and prices

Prices are USD per 1M tokens, input / output.

| Provider model | Input | Output |
| --- | --- | --- |
| atlas-smart-1 | 3.00 | 15.00 |
| atlas-long-1 | 1.50 | 6.00 |
| beacon-smart-1 | 2.50 | 12.50 |
| beacon-fast-1 | 0.50 | 1.50 |
| cobalt-fast-1 | 0.60 | 1.80 |
| cobalt-long-1 | 1.25 | 5.00 |

Logical model map: smart-1 routes atlas-smart-1 then beacon-smart-1; fast-1 routes beacon-fast-1 then cobalt-fast-1; longctx-1 routes cobalt-long-1 then atlas-long-1.

Simulated customers: Acme Health (support and research teams), Northwind Logistics (ops), and Globex Legal (intake, with a deliberately tiny 0.01 budget so budget exhaustion is easy to see).

## Verification

All numbers below come from runs in this repository, reproduced by CI.

- Test suite: 48 passed, 0 failed (routing, budget and ledger accounting, fallback, gate rules including the hold review flow, isolation, rate limiting, eval reproduction).
- Frozen eval: 40 of 40 cases passed.
  - routing: 8/8
  - budget: 6/6
  - fallback: 6/6
  - outage_error: 4/4
  - isolation: 6/6
  - gate: 6/6
  - ratelimit: 4/4
- Global invariants across the whole eval: 0 over-budget completions, 0 cross-customer leaks, 0 fabricated completions.
- The eval case file is frozen: eval/GOLDEN.txt records its SHA-256, the runner checks it on every run, and a test asserts the committed results reproduce exactly.
- Demo snapshot: a scripted run of 16 steps (routing, budget exhaustion, a PII hold and approval, an outage with failover, an all-providers-down error, a rate-limit block) producing 12 ledger entries, rendered statically from docs/snapshot.json.

## Layout

- src/gatewaykit/ - the gateway: config loading, simulated providers, the gate, the spend ledger, routing and failover, hold review, reporting.
- data/config.json - providers, prices, the model map, customers, keys, and the deployment runbook. A field deployment is an edit to this file.
- eval/ - the frozen eval: cases.json, run_eval.py, GOLDEN.txt, results.json.
- tests/ - the pytest suite.
- scripts/make_snapshot.py - regenerates the demo snapshot from a real scripted run.
- docs/ - the static demo dashboard (no backend, no build step).
- Dockerfile - a deployment-check image that installs the kit and runs the tests, the frozen eval, and the snapshot build. Building the image was not verified in the authoring environment (no Docker daemon there); the commands are the same ones CI runs.

## Run it

    python -m pytest tests/ -q     # 48 tests
    python eval/run_eval.py        # frozen eval, writes eval/results.json
    python scripts/make_snapshot.py  # rebuild docs/snapshot.json
    # then serve docs/ with any static file server to view the demo

Python 3.10 or newer. No dependencies beyond pytest for the tests.
