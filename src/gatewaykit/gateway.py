"""The gateway itself.

One OpenAI-compatible request shape in, one response out. The gateway
authenticates a virtual key, runs the deterministic gate, routes to
the mapped provider for the logical model, fails over on a simulated
outage, charges the spend ledger for completions only, and logs every
routing event and gate decision.

Time is a logical clock that starts at a fixed epoch and only moves
when advance_time() is called. Rate-limit windows and log timestamps
are therefore deterministic, which is what makes the frozen eval
reproducible. A production gateway would use wall-clock time; nothing
else about the rate-limit logic would change.
"""

import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from gatewaykit.gate import scan_pii, worst_case_estimate
from gatewaykit.ledger import SpendLedger, cost_usd, money
from gatewaykit.providers import SimulatedProvider, prompt_text, prompt_tokens

EPOCH = 1767225600  # 2026-01-01T00:00:00Z, the logical clock's start.


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class GatewayResponse:
    status: str  # completed | blocked | held | error
    body: dict

    def to_dict(self) -> dict:
        return self.body


@dataclass
class VirtualKey:
    api_key: str
    key_id: str
    customer_id: str
    team: str
    allowed_models: list[str]
    budget: Decimal
    rate_limit_per_minute: int


@dataclass
class Hold:
    hold_id: str
    key_id: str
    customer_id: str
    request: dict
    patterns: list[str]
    status: str = "pending"  # pending | approved | rejected
    result_status: str | None = None

    def to_dict(self) -> dict:
        return {
            "hold_id": self.hold_id,
            "key_id": self.key_id,
            "customer_id": self.customer_id,
            "model": self.request.get("model"),
            "patterns": self.patterns,
            "status": self.status,
            "result_status": self.result_status,
        }


@dataclass
class Gateway:
    config: dict
    providers: dict = field(init=False)
    keys_by_secret: dict = field(init=False)
    customers: dict = field(init=False)
    model_map: dict = field(init=False)
    ledger: SpendLedger = field(init=False)
    gate_log: list = field(init=False)
    routing_events: list = field(init=False)
    holds: dict = field(init=False)
    now: int = field(init=False)
    _seq: int = field(init=False)
    _hold_seq: int = field(init=False)
    _rate_admissions: dict = field(init=False)

    def __post_init__(self):
        self.providers = {}
        for p in self.config["providers"]:
            models = {
                model: {
                    "price_in": Decimal(prices["price_in_per_1m"]),
                    "price_out": Decimal(prices["price_out_per_1m"]),
                }
                for model, prices in p["models"].items()
            }
            self.providers[p["provider_id"]] = SimulatedProvider(
                p["provider_id"], p["name"], models
            )
        self.customers = {c["customer_id"]: c for c in self.config["customers"]}
        self.keys_by_secret = {}
        for k in self.config["keys"]:
            key = VirtualKey(
                api_key=k["api_key"],
                key_id=k["key_id"],
                customer_id=k["customer_id"],
                team=k["team"],
                allowed_models=list(k["allowed_models"]),
                budget=Decimal(k["budget_usd"]),
                rate_limit_per_minute=int(k["rate_limit_per_minute"]),
            )
            self.keys_by_secret[key.api_key] = key
        self.model_map = self.config["model_map"]
        self.ledger = SpendLedger()
        self.gate_log = []
        self.routing_events = []
        self.holds = {}
        self.now = EPOCH
        self._seq = 0
        self._hold_seq = 0
        self._rate_admissions = {}

    # ----- operator controls (the simulated world) -----

    def set_outage(self, provider_id: str, down: bool) -> None:
        self.providers[provider_id].up = not down

    def provider_up(self, provider_id: str) -> bool:
        return self.providers[provider_id].up

    def advance_time(self, seconds: int) -> None:
        self.now += int(seconds)

    # ----- logging -----

    def _gate_log(self, decision, reason, key, model, detail=""):
        self._seq += 1
        self.gate_log.append(
            {
                "seq": self._seq,
                "ts": self.now,
                "time": iso(self.now),
                "decision": decision,
                "reason": reason,
                "key_id": key.key_id if key else None,
                "customer_id": key.customer_id if key else None,
                "model": model,
                "detail": detail,
            }
        )

    def _routing_log(self, event_type, key, model, provider, detail=""):
        self._seq += 1
        self.routing_events.append(
            {
                "seq": self._seq,
                "ts": self.now,
                "time": iso(self.now),
                "type": event_type,
                "key_id": key.key_id if key else None,
                "customer_id": key.customer_id if key else None,
                "model": model,
                "provider": provider,
                "detail": detail,
            }
        )

    # ----- the request path -----

    def chat_completion(self, api_key: str, request: dict) -> GatewayResponse:
        return self._dispatch(api_key, request, from_hold=False)

    def _dispatch(self, api_key: str, request: dict, from_hold: bool) -> GatewayResponse:
        model = request.get("model")
        messages = request.get("messages", [])
        max_tokens = int(request.get("max_tokens", 256))
        text = prompt_text(messages)
        ptoks = prompt_tokens(messages)

        key = self.keys_by_secret.get(api_key)
        if key is None:
            self._gate_log("block", "unknown_key", None, model)
            return GatewayResponse(
                "blocked",
                {
                    "error": {
                        "type": "gate_blocked",
                        "reason": "unknown_key",
                        "message": "The API key is not a known virtual key.",
                    }
                },
            )

        targets = self.model_map.get(model)
        if targets is None:
            self._gate_log("block", "unknown_model", key, model)
            return GatewayResponse(
                "blocked",
                {
                    "error": {
                        "type": "gate_blocked",
                        "reason": "unknown_model",
                        "message": f"No provider mapping exists for model {model!r}.",
                    },
                    "x_gateway": {"customer_id": key.customer_id, "key_id": key.key_id},
                },
            )

        if model not in key.allowed_models:
            self._gate_log("block", "model_not_allowed", key, model)
            return GatewayResponse(
                "blocked",
                {
                    "error": {
                        "type": "gate_blocked",
                        "reason": "model_not_allowed",
                        "message": f"Key {key.key_id} is not allowed to use model {model!r}.",
                    },
                    "x_gateway": {"customer_id": key.customer_id, "key_id": key.key_id},
                },
            )

        if not from_hold:
            findings = scan_pii(text)
            if findings:
                self._hold_seq += 1
                hold_id = f"hold-{self._hold_seq:03d}"
                self.holds[hold_id] = Hold(
                    hold_id=hold_id,
                    key_id=key.key_id,
                    customer_id=key.customer_id,
                    request=copy.deepcopy(request),
                    patterns=findings,
                )
                self._gate_log(
                    "hold", "pii_detected", key, model, detail=",".join(findings)
                )
                return GatewayResponse(
                    "held",
                    {
                        "object": "gateway.hold",
                        "status": "held",
                        "hold_id": hold_id,
                        "reason": "pii_detected",
                        "patterns": findings,
                        "message": (
                            "Prompt matched PII patterns and is held for review. "
                            "It has not been sent to any provider and has not been charged."
                        ),
                        "x_gateway": {"customer_id": key.customer_id, "key_id": key.key_id},
                    },
                )

        priced_targets = [
            (t, *self.providers[t["provider"]].prices(t["model"])) for t in targets
        ]
        estimate = worst_case_estimate(
            ptoks, max_tokens, [(pi, po) for _, pi, po in priced_targets]
        )
        spent = self.ledger.total_for_key(key.key_id)
        if spent + estimate > key.budget:
            self._gate_log(
                "block",
                "budget_exceeded",
                key,
                model,
                detail=f"spent={spent} estimate={estimate} budget={key.budget}",
            )
            return GatewayResponse(
                "blocked",
                {
                    "error": {
                        "type": "gate_blocked",
                        "reason": "budget_exceeded",
                        "message": (
                            f"Key {key.key_id} has spent {spent} of its {key.budget} "
                            f"budget; this request could cost up to {estimate}."
                        ),
                    },
                    "x_gateway": {"customer_id": key.customer_id, "key_id": key.key_id},
                },
            )

        admitted = [
            t for t in self._rate_admissions.get(key.key_id, []) if t > self.now - 60
        ]
        if len(admitted) >= key.rate_limit_per_minute:
            self._rate_admissions[key.key_id] = admitted
            self._gate_log("block", "rate_limit_exceeded", key, model)
            return GatewayResponse(
                "blocked",
                {
                    "error": {
                        "type": "gate_blocked",
                        "reason": "rate_limit_exceeded",
                        "message": (
                            f"Key {key.key_id} is limited to "
                            f"{key.rate_limit_per_minute} requests per minute."
                        ),
                    },
                    "x_gateway": {"customer_id": key.customer_id, "key_id": key.key_id},
                },
            )
        admitted.append(self.now)
        self._rate_admissions[key.key_id] = admitted
        self._gate_log("allow", "passed", key, model)

        attempts = []
        for target, price_in, price_out in priced_targets:
            provider = self.providers[target["provider"]]
            if not provider.up:
                attempts.append(
                    {"provider": provider.provider_id, "model": target["model"],
                     "result": "provider_down"}
                )
                self._routing_log(
                    "provider_down", key, model, provider.provider_id,
                    detail=f"{target['model']} unavailable",
                )
                continue
            content, ctoks = provider.complete(target["model"], text, max_tokens)
            cost = money(cost_usd(ptoks, price_in) + cost_usd(ctoks, price_out))
            failover = len(attempts) > 0
            self.ledger.add(
                ts=self.now,
                key_id=key.key_id,
                customer_id=key.customer_id,
                team=key.team,
                logical_model=model,
                provider=provider.provider_id,
                provider_model=target["model"],
                prompt_tokens=ptoks,
                completion_tokens=ctoks,
                cost=cost,
                failover=failover,
            )
            self._routing_log(
                "route", key, model, provider.provider_id,
                detail=f"served by {target['model']}",
            )
            if failover:
                self._routing_log(
                    "failover", key, model, provider.provider_id,
                    detail=(
                        f"{attempts[0]['provider']} down, failed over to "
                        f"{provider.provider_id}"
                    ),
                )
            self._seq += 1
            return GatewayResponse(
                "completed",
                {
                    "id": f"chatcmpl-gfk-{self._seq:04d}",
                    "object": "chat.completion",
                    "created": self.now,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": ptoks,
                        "completion_tokens": ctoks,
                        "total_tokens": ptoks + ctoks,
                    },
                    "x_gateway": {
                        "customer_id": key.customer_id,
                        "team": key.team,
                        "key_id": key.key_id,
                        "provider": provider.provider_id,
                        "provider_model": target["model"],
                        "cost_usd": str(cost),
                        "failover": failover,
                        "attempts": attempts,
                    },
                },
            )

        self._routing_log(
            "provider_error", key, model, None,
            detail="all configured providers down",
        )
        return GatewayResponse(
            "error",
            {
                "error": {
                    "type": "provider_unavailable",
                    "reason": "all_providers_down",
                    "message": (
                        f"Every configured provider for model {model!r} is currently "
                        "down. No completion was generated and nothing was charged."
                    ),
                },
                "x_gateway": {
                    "customer_id": key.customer_id,
                    "key_id": key.key_id,
                    "attempts": attempts,
                },
            },
        )

    # ----- hold review -----

    def approve_hold(self, hold_id: str) -> GatewayResponse:
        hold = self.holds[hold_id]
        if hold.status != "pending":
            raise ValueError(f"hold {hold_id} is already {hold.status}")
        hold.status = "approved"
        key = next(k for k in self.keys_by_secret.values() if k.key_id == hold.key_id)
        response = self._dispatch(key.api_key, hold.request, from_hold=True)
        hold.result_status = response.status
        return response

    def reject_hold(self, hold_id: str) -> dict:
        hold = self.holds[hold_id]
        if hold.status != "pending":
            raise ValueError(f"hold {hold_id} is already {hold.status}")
        hold.status = "rejected"
        hold.result_status = "rejected"
        return {"status": "rejected", "hold_id": hold_id}

    # ----- reporting (isolation by construction: every view is
    # filtered to the requesting key's own customer) -----

    def _key_summary(self, key: VirtualKey) -> dict:
        spent = self.ledger.total_for_key(key.key_id)
        return {
            "key_id": key.key_id,
            "customer_id": key.customer_id,
            "team": key.team,
            "allowed_models": list(key.allowed_models),
            "budget_usd": str(key.budget),
            "spent_usd": str(spent),
            "remaining_usd": str(money(key.budget - spent)),
            "rate_limit_per_minute": key.rate_limit_per_minute,
            "requests_completed": len(
                [e for e in self.ledger.entries if e.key_id == key.key_id]
            ),
        }

    def report_for_key(self, api_key: str) -> dict:
        key = self.keys_by_secret.get(api_key)
        if key is None:
            return {"error": {"type": "gate_blocked", "reason": "unknown_key"}}
        return {
            "customer_id": key.customer_id,
            "team": key.team,
            "key": self._key_summary(key),
            "ledger": self.ledger.entries_for_key(key.key_id),
            "gate_decisions": [g for g in self.gate_log if g["key_id"] == key.key_id],
            "routing_events": [
                r for r in self.routing_events if r["key_id"] == key.key_id
            ],
            "holds": [
                h.to_dict() for h in self.holds.values() if h.key_id == key.key_id
            ],
        }

    def customer_report(self, customer_id: str) -> dict:
        customer = self.customers[customer_id]
        keys = [k for k in self.keys_by_secret.values() if k.customer_id == customer_id]
        return {
            "customer_id": customer_id,
            "name": customer["name"],
            "total_spent_usd": str(self.ledger.total_for_customer(customer_id)),
            "keys": [self._key_summary(k) for k in keys],
            "spend_by_team": {
                team: str(self.ledger.total_for_team(customer_id, team))
                for team in sorted({k.team for k in keys})
            },
            "spend_by_model": {
                model: str(self.ledger.total_for_model(customer_id, model))
                for model in sorted(
                    {e.logical_model for e in self.ledger.entries
                     if e.customer_id == customer_id}
                )
            },
            "ledger": self.ledger.entries_for_customer(customer_id),
            "gate_decisions": [
                g for g in self.gate_log if g["customer_id"] == customer_id
            ],
            "routing_events": [
                r for r in self.routing_events if r["customer_id"] == customer_id
            ],
            "holds": [
                h.to_dict() for h in self.holds.values()
                if h.customer_id == customer_id
            ],
        }
