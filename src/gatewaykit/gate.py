"""The deterministic gate on gateway traffic.

Following the Reliable Gate pattern: no model sits in the decision
path. Every request is checked against plain rules, in a fixed order,
and every decision is logged with its reason.

Check order (first failure wins):
  1. unknown_key        - the API key is not a known virtual key.
  2. unknown_model      - the logical model is not in the model map.
  3. model_not_allowed  - the key's allowed-model list excludes it.
  4. pii_detected       - the prompt matches a PII pattern. The request
                          is HELD for human review, not blocked: it is
                          not sent to any provider and not charged
                          until an operator approves the hold.
  5. budget_exceeded    - spent plus the worst-case estimate for this
                          request would exceed the key's budget. The
                          estimate prices the request at max_tokens of
                          output on the most expensive configured route
                          for the model, so a request the gate admits
                          can never complete over budget, even after a
                          failover to a pricier provider.
  6. rate_limit_exceeded - the key has used its per-minute allowance.
                          Only requests admitted past this check consume
                          a rate-limit slot.

PII detection is pattern-based (regular expressions for email, phone,
SSN-style, and card-style strings). It will miss obfuscated PII and can
false-positive on lookalike strings; the README states both limits.
"""

import re
from decimal import Decimal

from gatewaykit.ledger import cost_usd

PII_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("card", re.compile(r"\b(?:\d{4}[- ]){3}\d{4}\b")),
    ("phone", re.compile(r"(?:\b\d{3}[-.]\d{3}[-.]\d{4}\b|\(\d{3}\)\s*\d{3}[-.]\d{4})")),
]


def scan_pii(text: str) -> list[str]:
    """Return the names of every PII pattern that matches, in the
    fixed pattern order above. Empty list means no pattern matched."""
    return [name for name, pattern in PII_PATTERNS if pattern.search(text)]


def worst_case_estimate(
    prompt_token_count: int, max_tokens: int, targets: list[tuple[Decimal, Decimal]]
) -> Decimal:
    """The most this request could possibly cost: prompt tokens plus a
    full max_tokens completion, priced on the most expensive target."""
    worst = Decimal("0")
    for price_in, price_out in targets:
        estimate = cost_usd(prompt_token_count, price_in) + cost_usd(max_tokens, price_out)
        if estimate > worst:
            worst = estimate
    return worst
