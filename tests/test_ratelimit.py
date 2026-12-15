"""Rate limiting: per key, per minute, on the logical clock."""

from conftest import req


def test_allowance_then_block(gateway):
    # acme-research is limited to 3 requests per minute.
    statuses = []
    for _ in range(4):
        r = gateway.chat_completion(
            "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
        )
        statuses.append(r.status)
    assert statuses == ["completed", "completed", "completed", "blocked"]
    r = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
    )
    assert r.body["error"]["reason"] == "rate_limit_exceeded"


def test_window_resets_when_time_advances(gateway):
    for _ in range(3):
        gateway.chat_completion(
            "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
        )
    blocked = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
    )
    assert blocked.status == "blocked"
    gateway.advance_time(61)
    r = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
    )
    assert r.status == "completed"


def test_limits_are_per_key(gateway):
    for _ in range(3):
        gateway.chat_completion(
            "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
        )
    blocked = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
    )
    assert blocked.status == "blocked"
    other = gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    assert other.status == "completed"


def test_held_requests_do_not_consume_slots(gateway):
    held = gateway.chat_completion(
        "sk-gfk-acme-research",
        req("smart-1", "Send the summary to jane.doe@example.com today."),
    )
    assert held.status == "held"
    statuses = []
    for _ in range(4):
        r = gateway.chat_completion(
            "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
        )
        statuses.append(r.status)
    assert statuses == ["completed", "completed", "completed", "blocked"]


def test_blocked_requests_do_not_consume_slots(gateway):
    for _ in range(2):
        r = gateway.chat_completion(
            "sk-gfk-acme-research", req("fast-1", "Summarize the onboarding checklist.")
        )
        assert r.status == "blocked"
        assert r.body["error"]["reason"] == "model_not_allowed"
    statuses = []
    for _ in range(4):
        r = gateway.chat_completion(
            "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
        )
        statuses.append(r.status)
    assert statuses == ["completed", "completed", "completed", "blocked"]


def test_rate_limited_requests_charge_nothing(gateway):
    for _ in range(4):
        gateway.chat_completion(
            "sk-gfk-acme-research", req("smart-1", "Summarize this study abstract.")
        )
    assert len(gateway.ledger.entries) == 3
