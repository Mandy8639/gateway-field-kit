"""Routing: the logical model name decides the provider, by config."""

import copy

from conftest import req
from gatewaykit.config import load_config
from gatewaykit.gateway import Gateway


def test_fast1_routes_to_beacon_primary(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    assert r.status == "completed"
    xg = r.body["x_gateway"]
    assert xg["provider"] == "beacon"
    assert xg["provider_model"] == "beacon-fast-1"
    assert xg["failover"] is False
    assert r.body["model"] == "fast-1"
    assert r.body["object"] == "chat.completion"


def test_smart1_routes_to_atlas_primary(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    assert r.body["x_gateway"]["provider"] == "atlas"
    assert r.body["x_gateway"]["provider_model"] == "atlas-smart-1"


def test_longctx1_routes_to_cobalt_primary(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-research", req("longctx-1", "Review a year of visit notes.")
    )
    assert r.body["x_gateway"]["provider"] == "cobalt"
    assert r.body["x_gateway"]["provider_model"] == "cobalt-long-1"


def test_remap_by_config_not_code():
    config = copy.deepcopy(load_config())
    config["model_map"]["smart-1"] = [
        {"provider": "beacon", "model": "beacon-smart-1"},
        {"provider": "atlas", "model": "atlas-smart-1"},
    ]
    gateway = Gateway(config)
    r = gateway.chat_completion(
        "sk-gfk-acme-research", req("smart-1", "Compare the two care protocols.")
    )
    assert r.status == "completed"
    assert r.body["x_gateway"]["provider"] == "beacon"
    assert r.body["x_gateway"]["failover"] is False


def test_usage_and_cost_fields_present(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.")
    )
    usage = r.body["usage"]
    assert usage["prompt_tokens"] > 0
    assert usage["completion_tokens"] > 0
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
    assert float(r.body["x_gateway"]["cost_usd"]) > 0


def test_completion_never_exceeds_max_tokens(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-support", req("fast-1", "Summarize the onboarding checklist.", 25)
    )
    assert r.status == "completed"
    assert r.body["usage"]["completion_tokens"] <= 25


def test_unknown_model_blocked(gateway):
    r = gateway.chat_completion(
        "sk-gfk-acme-support", req("nope-1", "Summarize the onboarding checklist.")
    )
    assert r.status == "blocked"
    assert r.body["error"]["reason"] == "unknown_model"
    assert len(gateway.ledger.entries) == 0


def test_deterministic_same_request_same_completion(gateway):
    request = req("fast-1", "Summarize the onboarding checklist.")
    first = gateway.chat_completion("sk-gfk-acme-support", request)
    second = gateway.chat_completion("sk-gfk-acme-support", request)
    assert first.body["choices"] == second.body["choices"]
    assert first.body["usage"] == second.body["usage"]
    assert first.body["x_gateway"]["cost_usd"] == second.body["x_gateway"]["cost_usd"]
