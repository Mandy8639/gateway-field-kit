"""The deterministic gate: blocks, holds, and the review flow."""

import pytest
from conftest import req


def test_unknown_key_blocked(gateway):
    r = gateway.chat_completion("sk-gfk-nobody", req("fast-1", "Summarize this."))
    assert r.status == "blocked"
    assert r.body["error"]["reason"] == "unknown_key"
    assert len(gateway.ledger.entries) == 0


def test_model_not_allowed_blocked(gateway):
    r = gateway.chat_completion(
        "sk-gfk-northwind-ops", req("smart-1", "Compare the two care protocols.")
    )
    assert r.status == "blocked"
    assert r.body["error"]["reason"] == "model_not_allowed"


@pytest.mark.parametrize(
    "text,pattern",
    [
        ("Send the summary to jane.doe@example.com today.", "email"),
        ("Call the driver at 555-214-7788 about the delay.", "phone"),
        ("Call the office at (555) 214-7788 this morning.", "phone"),
        ("The form lists SSN 123-45-6789 for the applicant.", "ssn"),
        ("Charge the card 4111 1111 1111 1111 for the deposit.", "card"),
        ("Charge the card 4111-1111-1111-1111 for the deposit.", "card"),
    ],
)
def test_pii_prompts_are_held(gateway, text, pattern):
    r = gateway.chat_completion("sk-gfk-acme-support", req("fast-1", text))
    assert r.status == "held"
    assert r.body["reason"] == "pii_detected"
    assert pattern in r.body["patterns"]
    assert "choices" not in r.body


def test_held_request_is_not_sent_and_not_charged(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-support",
        req("fast-1", "Send the summary to jane.doe@example.com today."),
    )
    assert r.status == "held"
    for provider in gateway.providers.values():
        assert provider.calls == 0
    assert len(gateway.ledger.entries) == 0
    hold = gateway.holds[r.body["hold_id"]]
    assert hold.status == "pending"
    assert hold.patterns == ["email"]


def test_multiple_patterns_reported_together(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-support",
        req("fast-1", "Email jane.doe@example.com or call 555-214-7788."),
    )
    assert r.status == "held"
    assert sorted(r.body["patterns"]) == ["email", "phone"]


def test_clean_prompt_mentioning_email_is_not_held(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-support",
        req("fast-1", "Email etiquette training is scheduled for the support team."),
    )
    assert r.status == "completed"


def test_approve_hold_completes_and_charges(gateway):
    held = gateway.chat_completion(
        "sk-gfk-acme-support",
        req("fast-1", "Send the summary to jane.doe@example.com today."),
    )
    r = gateway.approve_hold(held.body["hold_id"])
    assert r.status == "completed"
    assert r.body["x_gateway"]["provider"] == "beacon"
    assert len(gateway.ledger.entries) == 1
    hold = gateway.holds[held.body["hold_id"]]
    assert hold.status == "approved"
    assert hold.result_status == "completed"


def test_reject_hold_discards_request(gateway):
    held = gateway.chat_completion(
        "sk-gfk-acme-support",
        req("fast-1", "Send the summary to jane.doe@example.com today."),
    )
    outcome = gateway.reject_hold(held.body["hold_id"])
    assert outcome["status"] == "rejected"
    assert len(gateway.ledger.entries) == 0
    for provider in gateway.providers.values():
        assert provider.calls == 0
    with pytest.raises(ValueError):
        gateway.approve_hold(held.body["hold_id"])


def test_gate_decisions_are_logged_with_reasons(gateway):
    gateway.chat_completion("sk-gfk-nobody", req("fast-1", "Summarize this."))
    gateway.chat_completion(
        "sk-gfk-acme-support",
        req("fast-1", "Send the summary to jane.doe@example.com today."),
    )
    gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    decisions = [(g["decision"], g["reason"]) for g in gateway.gate_log]
    assert ("block", "unknown_key") in decisions
    assert ("hold", "pii_detected") in decisions
    assert ("allow", "passed") in decisions
