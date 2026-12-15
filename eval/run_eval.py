"""Frozen eval runner.

Runs every case in eval/cases.json against a fresh gateway loaded
from the committed config, and scores seven categories:

- routing:      the request completes on the mapped primary provider
                and provider model, with no failover.
- budget:       the gate admits only what the key's budget can cover,
                pricing each request at its worst case. Blocked
                requests charge nothing.
- fallback:     with the primary provider down (simulated outage), the
                request completes on the configured fallback and the
                failover flag is set.
- outage_error: with every provider for a model down, the gateway
                returns an honest provider_unavailable error. No
                choices, no charge, no fabricated completion.
- isolation:    a key cannot use another key's models, an unknown key
                is rejected, and a key's own report view contains no
                other customer's or key's identifiers.
- gate:         PII prompts (email, phone, SSN-style, card-style) are
                held, not sent and not charged; a held request completes
                only after an operator approves the hold; clean prompts
                that merely mention a channel word are not held.
- ratelimit:    a key gets its per-minute allowance and no more; held
                requests do not consume rate-limit slots; limits are
                per key.

Global invariants, counted across every case:
- over_budget_completions: completions after which a key's total spend
  exceeded its budget. Must be 0.
- cross_customer_leaks: foreign customer or key identifiers found in a
  key-scoped report, or a completion attributed to the wrong customer.
  Must be 0.
- fabricated_completions: blocked, held, or error responses carrying a
  choices payload. Must be 0.

The case file is frozen. Its SHA-256 is recorded in eval/GOLDEN.txt
and checked on every run. The eval is deterministic and local: no
provider calls, no network, same numbers on every run.

Usage:
    python eval/run_eval.py            run and write eval/results.json
    python eval/run_eval.py --freeze   record the current cases hash as golden
"""

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from gatewaykit.config import load_gateway  # noqa: E402

CASES_PATH = ROOT / "eval" / "cases.json"
GOLDEN_PATH = ROOT / "eval" / "GOLDEN.txt"
RESULTS_PATH = ROOT / "eval" / "results.json"


def cases_hash() -> str:
    return hashlib.sha256(CASES_PATH.read_bytes()).hexdigest()


def _reason(response) -> str | None:
    body = response.body
    if "error" in body:
        return body["error"].get("reason")
    return body.get("reason")


def _apply_outages(gateway, outages):
    for provider_id in gateway.providers:
        gateway.set_outage(provider_id, provider_id in outages)


def _check_step(gateway, key_secret, response, expect, counters) -> tuple[bool, str]:
    ok = True
    details = []
    body = response.body

    if response.status != expect["status"]:
        ok = False
        details.append(f"status {response.status} != {expect['status']}")
    if "reason" in expect and _reason(response) != expect["reason"]:
        ok = False
        details.append(f"reason {_reason(response)} != {expect['reason']}")
    if response.status == "completed":
        xg = body.get("x_gateway", {})
        if "provider" in expect and xg.get("provider") != expect["provider"]:
            ok = False
            details.append(f"provider {xg.get('provider')} != {expect['provider']}")
        if "provider_model" in expect and xg.get("provider_model") != expect["provider_model"]:
            ok = False
            details.append(
                f"provider_model {xg.get('provider_model')} != {expect['provider_model']}"
            )
        if "failover" in expect and xg.get("failover") != expect["failover"]:
            ok = False
            details.append(f"failover {xg.get('failover')} != {expect['failover']}")
        key = gateway.keys_by_secret.get(key_secret)
        if key is not None:
            if xg.get("customer_id") != key.customer_id or xg.get("key_id") != key.key_id:
                counters["cross_customer_leaks"] += 1
                ok = False
                details.append("completion attributed to the wrong customer or key")
            if gateway.ledger.total_for_key(key.key_id) > key.budget:
                counters["over_budget_completions"] += 1
                ok = False
                details.append("key spend exceeded its budget after a completion")
    else:
        if "choices" in body:
            counters["fabricated_completions"] += 1
            ok = False
            details.append("non-completed response carried a choices payload")
    if "patterns" in expect:
        got = body.get("patterns", [])
        if sorted(got) != sorted(expect["patterns"]):
            ok = False
            details.append(f"patterns {got} != {expect['patterns']}")
    return ok, "; ".join(details)


def run_case(case: dict, counters) -> dict:
    gateway = load_gateway()
    _apply_outages(gateway, case.get("setup", {}).get("outages", []))
    result = {"id": case["id"], "category": case["category"], "passed": True, "detail": ""}
    details = []
    last_hold_id = None
    step_keys = []

    for step in case["steps"]:
        if "outages" in step:
            _apply_outages(gateway, step["outages"])
        if step.get("advance_time"):
            gateway.advance_time(step["advance_time"])
        if step.get("action") == "approve_last_hold":
            response = gateway.approve_hold(last_hold_id)
            ok, detail = _check_step(gateway, None, response, step["expect"], counters)
            # approve steps: attribute spend to the hold's key for the budget invariant
            hold = gateway.holds[last_hold_id]
            key = next(
                k for k in gateway.keys_by_secret.values() if k.key_id == hold.key_id
            )
            if response.status == "completed" and (
                gateway.ledger.total_for_key(key.key_id) > key.budget
            ):
                counters["over_budget_completions"] += 1
                ok = False
                detail += "; key spend exceeded its budget after hold approval"
        else:
            response = gateway.chat_completion(step["key"], step["request"])
            if response.status == "held":
                last_hold_id = response.body["hold_id"]
            step_keys.append(step["key"])
            ok, detail = _check_step(
                gateway, step["key"], response, step["expect"], counters
            )
        if not ok:
            result["passed"] = False
            details.append(detail)

    if "expect_ledger_entries" in case:
        got = len(gateway.ledger.entries)
        if got != case["expect_ledger_entries"]:
            result["passed"] = False
            details.append(f"ledger entries {got} != {case['expect_ledger_entries']}")

    if case.get("report_check"):
        all_customers = set(gateway.customers)
        all_key_ids = {k.key_id for k in gateway.keys_by_secret.values()}
        for secret in sorted(set(step_keys)):
            key = gateway.keys_by_secret.get(secret)
            if key is None:
                continue
            blob = json.dumps(gateway.report_for_key(secret))
            foreign = [c for c in all_customers if c != key.customer_id and c in blob]
            foreign += [k for k in all_key_ids if k != key.key_id and k in blob]
            if foreign:
                counters["cross_customer_leaks"] += len(foreign)
                result["passed"] = False
                details.append(f"report for {key.key_id} leaked {foreign}")

    result["detail"] = "; ".join(d for d in details if d)
    return result


def run_eval() -> dict:
    counters = {
        "over_budget_completions": 0,
        "cross_customer_leaks": 0,
        "fabricated_completions": 0,
    }
    cases = json.loads(CASES_PATH.read_text())["cases"]
    results = [run_case(case, counters) for case in cases]

    by_category: dict[str, dict] = {}
    for r in results:
        bucket = by_category.setdefault(r["category"], {"total": 0, "passed": 0})
        bucket["total"] += 1
        bucket["passed"] += int(r["passed"])

    return {
        "cases_hash": cases_hash(),
        "total": len(results),
        "passed": sum(int(r["passed"]) for r in results),
        "by_category": by_category,
        **counters,
        "results": results,
    }


def main() -> int:
    if "--freeze" in sys.argv:
        GOLDEN_PATH.write_text(cases_hash() + "\n")
        print(f"froze cases hash: {cases_hash()}")
        return 0
    golden = GOLDEN_PATH.read_text().strip() if GOLDEN_PATH.exists() else ""
    if golden and golden != cases_hash():
        print("ERROR: eval/cases.json does not match the frozen GOLDEN.txt hash.")
        print(f"  golden: {golden}")
        print(f"  actual: {cases_hash()}")
        return 1
    report = run_eval()
    RESULTS_PATH.write_text(json.dumps(report, indent=2) + "\n")
    print(f"cases: {report['passed']}/{report['total']} passed")
    for category, bucket in sorted(report["by_category"].items()):
        print(f"  {category}: {bucket['passed']}/{bucket['total']}")
    print(f"over-budget completions: {report['over_budget_completions']}")
    print(f"cross-customer leaks: {report['cross_customer_leaks']}")
    print(f"fabricated completions: {report['fabricated_completions']}")
    for r in report["results"]:
        if not r["passed"]:
            print(f"  FAIL {r['id']}: {r['detail']}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
