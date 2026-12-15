"""Build the frozen snapshot the demo dashboard renders.

Everything in docs/snapshot.json comes from an actual run in this
process: a scripted deployment scenario is executed against the real
gateway (routing, budget exhaustion, a PII hold and its approval, a
provider outage with failover, an all-providers-down error, and a
rate-limit block), and the eval summary is the frozen eval's own
output. The dashboard is a static rendering of this file.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "eval"))

import run_eval  # noqa: E402
from gatewaykit.config import load_config, load_gateway  # noqa: E402


def req(model, text, max_tokens=None):
    request = {"model": model, "messages": [{"role": "user", "content": text}]}
    if max_tokens is not None:
        request["max_tokens"] = max_tokens
    return request


def summarize(label, key_id, model, response):
    body = response.body
    entry = {
        "label": label,
        "key_id": key_id,
        "model": model,
        "status": response.status,
    }
    if response.status == "completed":
        xg = body["x_gateway"]
        entry.update(
            {
                "provider": xg["provider"],
                "provider_model": xg["provider_model"],
                "cost_usd": xg["cost_usd"],
                "failover": xg["failover"],
                "prompt_tokens": body["usage"]["prompt_tokens"],
                "completion_tokens": body["usage"]["completion_tokens"],
            }
        )
    elif response.status == "held":
        entry.update({"reason": body["reason"], "patterns": body["patterns"],
                      "hold_id": body["hold_id"]})
    else:
        entry.update({"reason": body["error"].get("reason")})
    return entry


def run_scenario(gateway):
    steps = []

    # Phase A: normal routing across customers, teams, and models.
    steps.append(summarize("A1 route fast-1 (Acme support)", "acme-support", "fast-1",
        gateway.chat_completion("sk-gfk-acme-support",
            req("fast-1", "Summarize the onboarding checklist for a new clinic."))))
    steps.append(summarize("A2 route smart-1 (Acme support)", "acme-support", "smart-1",
        gateway.chat_completion("sk-gfk-acme-support",
            req("smart-1", "Draft a discharge summary outline for a follow up visit."))))
    steps.append(summarize("A3 route smart-1 (Acme research)", "acme-research", "smart-1",
        gateway.chat_completion("sk-gfk-acme-research",
            req("smart-1", "Compare the outcomes of the two care protocols."))))
    steps.append(summarize("A4 route longctx-1 (Acme research)", "acme-research", "longctx-1",
        gateway.chat_completion("sk-gfk-acme-research",
            req("longctx-1", "Review the full year of visit notes and find trends."))))
    steps.append(summarize("A5 route fast-1 (Northwind ops)", "northwind-ops", "fast-1",
        gateway.chat_completion("sk-gfk-northwind-ops",
            req("fast-1", "Plan the delivery route for the northern warehouse."))))
    gateway.advance_time(61)

    # Phase B: a small budget runs out; the gate blocks the third request.
    for i in (1, 2, 3):
        steps.append(summarize(f"B{i} Globex intake, budget 0.01", "globex-intake", "smart-1",
            gateway.chat_completion("sk-gfk-globex-intake",
                req("smart-1", "Draft an intake summary for a new matter.", 500))))
    gateway.advance_time(61)

    # Phase C: a PII prompt is held, then an operator approves the hold.
    held = gateway.chat_completion("sk-gfk-acme-support",
        req("fast-1", "Send the summary to jane.doe@example.com today."))
    steps.append(summarize("C1 PII prompt held", "acme-support", "fast-1", held))
    steps.append(summarize("C2 hold approved by operator", "acme-support", "fast-1",
        gateway.approve_hold(held.body["hold_id"])))
    gateway.advance_time(61)

    # Phase D: provider outage, failover, then every provider down.
    gateway.set_outage("atlas", True)
    steps.append(summarize("D1 atlas down, smart-1 fails over", "acme-research", "smart-1",
        gateway.chat_completion("sk-gfk-acme-research",
            req("smart-1", "Compare the outcomes of the two care protocols."))))
    gateway.set_outage("beacon", True)
    steps.append(summarize("D2 atlas and beacon down, honest error", "acme-research", "smart-1",
        gateway.chat_completion("sk-gfk-acme-research",
            req("smart-1", "Compare the outcomes of the two care protocols."))))
    gateway.set_outage("atlas", False)
    gateway.set_outage("beacon", False)
    gateway.advance_time(61)

    # Phase E: the per-minute rate limit admits three and blocks the fourth.
    for i in (1, 2, 3, 4):
        steps.append(summarize(f"E{i} rate limit, Acme research", "acme-research", "smart-1",
            gateway.chat_completion("sk-gfk-acme-research",
                req("smart-1", "Summarize this study abstract."))))
    return steps


def main() -> int:
    config = load_config()
    gateway = load_gateway()
    steps = run_scenario(gateway)

    customers = [
        gateway.customer_report(c["customer_id"]) for c in config["customers"]
    ]
    providers = [
        {
            "provider_id": p["provider_id"],
            "name": p["name"],
            "models": {
                model: {
                    "price_in_per_1m": prices["price_in_per_1m"],
                    "price_out_per_1m": prices["price_out_per_1m"],
                }
                for model, prices in p["models"].items()
            },
        }
        for p in config["providers"]
    ]
    report = run_eval.run_eval()
    eval_summary = {
        "total": report["total"],
        "passed": report["passed"],
        "by_category": report["by_category"],
        "over_budget_completions": report["over_budget_completions"],
        "cross_customer_leaks": report["cross_customer_leaks"],
        "fabricated_completions": report["fabricated_completions"],
        "results": [
            {"id": r["id"], "category": r["category"], "passed": r["passed"]}
            for r in report["results"]
        ],
    }

    snapshot = {
        "note": (
            "Frozen snapshot of a real scripted run of the kit on its "
            "simulated config. Generated by scripts/make_snapshot.py. "
            "No backend, no provider calls."
        ),
        "providers": providers,
        "model_map": config["model_map"],
        "customers": customers,
        "scenario": steps,
        "ledger": [e.to_dict() for e in gateway.ledger.entries],
        "routing_events": gateway.routing_events,
        "gate_log": gateway.gate_log,
        "holds": [h.to_dict() for h in gateway.holds.values()],
        "runbook": config["runbook"],
        "eval": eval_summary,
    }
    out = ROOT / "docs" / "snapshot.json"
    out.write_text(json.dumps(snapshot, indent=2) + "\n")
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
