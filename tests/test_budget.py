"""Budget enforcement and ledger accounting."""

from decimal import Decimal

from conftest import req
from gatewaykit.ledger import cost_usd


def test_ledger_records_exact_cost(gateway):
    # Prompt is 8 words + 3 overhead = 11 prompt tokens. The simulated
    # beacon-fast-1 completion for it is 60 tokens. Prices: in 0.50,
    # out 1.50 per 1M tokens.
    r = gateway.chat_completion(
        "sk-gfk-acme-support",
        req("fast-1", "Summarize the onboarding checklist for a new clinic."),
    )
    assert r.status == "completed"
    assert r.body["usage"]["prompt_tokens"] == 11
    assert r.body["usage"]["completion_tokens"] == 60
    expected = cost_usd(11, Decimal("0.50")) + cost_usd(60, Decimal("1.50"))
    assert expected == Decimal("0.000096")
    assert gateway.ledger.total_for_key("acme-support") == expected
    entry = gateway.ledger.entries[0]
    assert entry.customer_id == "acme"
    assert entry.team == "support"
    assert entry.logical_model == "fast-1"
    assert entry.provider == "beacon"


def test_totals_by_team_customer_and_model(gateway):
    gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    support = gateway.ledger.total_for_team("acme", "support")
    research = gateway.ledger.total_for_team("acme", "research")
    assert gateway.ledger.total_for_customer("acme") == support + research
    assert gateway.ledger.total_for_model("acme", "fast-1") == support
    assert gateway.ledger.total_for_model("acme", "smart-1") == research
    assert gateway.ledger.total_for_customer("northwind") == Decimal("0")


def test_blocked_request_charges_nothing(gateway):
    r = gateway.chat_completion(
        "sk-gfk-globex-intake",
        req("smart-1", "Draft an intake summary for a new matter.", 2000),
    )
    assert r.status == "blocked"
    assert r.body["error"]["reason"] == "budget_exceeded"
    assert len(gateway.ledger.entries) == 0
    assert gateway.ledger.total_for_key("globex-intake") == Decimal("0")


def test_worst_case_estimate_uses_max_tokens(gateway):
    # The actual simulated completion would be short, but the gate
    # prices the request at a full max_tokens completion on the most
    # expensive route, so this is blocked before any provider is called.
    r = gateway.chat_completion(
        "sk-gfk-acme-research",
        req("smart-1", "Compare the two care protocols.", 200000),
    )
    assert r.status == "blocked"
    assert r.body["error"]["reason"] == "budget_exceeded"
    assert gateway.providers["atlas"].calls == 0


def test_budget_exhaustion_sequence(gateway):
    # globex-intake has a 0.01 budget. Each max_tokens=500 smart-1
    # request is estimated at 0.007533 worst case and actually charges
    # 0.002238, so exactly two complete before the gate blocks.
    statuses = []
    for _ in range(3):
        r = gateway.chat_completion(
            "sk-gfk-globex-intake",
            req("smart-1", "Draft an intake summary for a new matter.", 500),
        )
        statuses.append(r.status)
    assert statuses == ["completed", "completed", "blocked"]
    spent = gateway.ledger.total_for_key("globex-intake")
    assert spent == Decimal("0.004476")
    assert spent <= Decimal("0.01")


def test_failover_charges_actual_provider_prices(gateway):
    gateway.set_outage("atlas", True)
    r = gateway.chat_completion(
        "sk-gfk-globex-intake",
        req("smart-1", "Draft an intake summary for a new matter.", 100),
    )
    assert r.status == "completed"
    assert r.body["x_gateway"]["provider"] == "beacon"
    entry = gateway.ledger.entries[0]
    expected = cost_usd(entry.prompt_tokens, Decimal("2.50")) + cost_usd(
        entry.completion_tokens, Decimal("12.50")
    )
    assert entry.cost == expected
    assert entry.failover is True
