"""Fallbacks and honest errors when providers are down."""

from conftest import req


def test_smart1_fails_over_atlas_to_beacon(gateway):
    gateway.set_outage("atlas", True)
    r = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    assert r.status == "completed"
    xg = r.body["x_gateway"]
    assert xg["provider"] == "beacon"
    assert xg["provider_model"] == "beacon-smart-1"
    assert xg["failover"] is True
    assert xg["attempts"][0]["provider"] == "atlas"
    assert xg["attempts"][0]["result"] == "provider_down"


def test_fast1_fails_over_beacon_to_cobalt(gateway):
    gateway.set_outage("beacon", True)
    r = gateway.chat_completion(
        "sk-gfk-northwind-ops", req("fast-1", "Plan the delivery route.")
    )
    assert r.status == "completed"
    assert r.body["x_gateway"]["provider"] == "cobalt"
    assert r.body["x_gateway"]["provider_model"] == "cobalt-fast-1"


def test_longctx1_fails_over_cobalt_to_atlas(gateway):
    gateway.set_outage("cobalt", True)
    r = gateway.chat_completion(
        "sk-gfk-acme-research", req("longctx-1", "Review a year of visit notes.")
    )
    assert r.status == "completed"
    assert r.body["x_gateway"]["provider"] == "atlas"
    assert r.body["x_gateway"]["provider_model"] == "atlas-long-1"


def test_failover_is_logged_with_reason(gateway):
    gateway.set_outage("atlas", True)
    gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    types = [e["type"] for e in gateway.routing_events]
    assert "provider_down" in types
    assert "failover" in types
    failover = next(e for e in gateway.routing_events if e["type"] == "failover")
    assert "atlas" in failover["detail"]
    assert "beacon" in failover["detail"]


def test_all_providers_down_is_an_honest_error(gateway):
    gateway.set_outage("atlas", True)
    gateway.set_outage("beacon", True)
    r = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    assert r.status == "error"
    assert r.body["error"]["type"] == "provider_unavailable"
    assert "choices" not in r.body
    assert len(gateway.ledger.entries) == 0


def test_recovery_after_outage_ends(gateway):
    gateway.set_outage("atlas", True)
    gateway.set_outage("beacon", True)
    down = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    assert down.status == "error"
    gateway.set_outage("atlas", False)
    back = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    assert back.status == "completed"
    assert back.body["x_gateway"]["provider"] == "atlas"
    assert back.body["x_gateway"]["failover"] is False
