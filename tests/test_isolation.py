"""Isolation: a key sees and spends only against its own customer."""

import json
from decimal import Decimal

from conftest import req

FOREIGN_IDS = {
    "acme": ["northwind", "globex", "northwind-ops", "globex-intake"],
    "northwind": ["acme", "globex", "acme-support", "acme-research", "globex-intake"],
    "globex": ["acme", "northwind", "acme-support", "acme-research", "northwind-ops"],
}


def test_report_for_key_contains_no_foreign_identifiers(gateway):
    gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    gateway.chat_completion(
        "sk-gfk-northwind-ops", req("fast-1", "Plan the delivery route.")
    )
    gateway.chat_completion(
        "sk-gfk-globex-intake", req("smart-1", "Draft an intake summary.", 100)
    )
    for secret, customer in [
        ("sk-gfk-acme-support", "acme"),
        ("sk-gfk-northwind-ops", "northwind"),
        ("sk-gfk-globex-intake", "globex"),
    ]:
        blob = json.dumps(gateway.report_for_key(secret))
        for foreign in FOREIGN_IDS[customer]:
            assert foreign not in blob, f"{customer} report leaked {foreign}"


def test_spend_is_independent_per_customer(gateway):
    gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    assert gateway.ledger.total_for_customer("northwind") == Decimal("0")
    assert gateway.ledger.total_for_customer("globex") == Decimal("0")
    assert gateway.ledger.total_for_customer("acme") > Decimal("0")


def test_ledger_entries_carry_the_keys_own_customer(gateway):
    gateway.chat_completion(
        "sk-gfk-northwind-ops", req("fast-1", "Plan the delivery route.")
    )
    entry = gateway.ledger.entries[0]
    assert entry.customer_id == "northwind"
    assert entry.key_id == "northwind-ops"
    assert entry.team == "ops"


def test_customer_report_only_covers_that_customer(gateway):
    gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    gateway.chat_completion(
        "sk-gfk-northwind-ops", req("fast-1", "Plan the delivery route.")
    )
    report = gateway.customer_report("acme")
    assert {k["key_id"] for k in report["keys"]} == {"acme-support", "acme-research"}
    assert all(e["customer_id"] == "acme" for e in report["ledger"])
    blob = json.dumps(report)
    assert "northwind" not in blob
    assert "globex" not in blob


def test_report_for_unknown_key_is_an_error(gateway):
    report = gateway.report_for_key("sk-gfk-nobody")
    assert report["error"]["reason"] == "unknown_key"


def test_key_cannot_spend_against_another_keys_budget(gateway):
    # globex-intake's tiny budget is its own: acme traffic neither
    # draws it down nor is blocked by it, and globex stays blocked
    # by its own budget after its own two completions.
    gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    assert gateway.ledger.total_for_key("globex-intake") == Decimal("0")
    statuses = []
    for _ in range(3):
        r = gateway.chat_completion(
            "sk-gfk-globex-intake",
            req("smart-1", "Draft an intake summary for a new matter.", 500),
        )
        statuses.append(r.status)
    assert statuses == ["completed", "completed", "blocked"]
