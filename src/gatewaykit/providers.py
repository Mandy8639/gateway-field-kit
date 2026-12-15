"""Simulated providers.

A simulated provider is a deterministic stand-in for a real model
provider. It never calls a network, never reads an API key, and its
output is a pure function of the request: the same prompt to the same
provider model always produces the same completion and the same token
count. That is what makes the frozen eval reproducible.

Token counting is the kit's own documented tokenizer: one token per
whitespace-separated word, plus 3 tokens of overhead per chat message
on the prompt side. It is not any real provider's tokenizer, and the
README says so.
"""

import hashlib
from decimal import Decimal

MESSAGE_OVERHEAD_TOKENS = 3

_FILLER = (
    "This simulated provider returns deterministic filler text so that "
    "token accounting, routing, and failover behavior can be verified "
    "exactly, with no live model in the loop."
)


def count_tokens(text: str) -> int:
    return len(text.split())


def prompt_tokens(messages: list[dict]) -> int:
    return sum(MESSAGE_OVERHEAD_TOKENS + count_tokens(m.get("content", "")) for m in messages)


def prompt_text(messages: list[dict]) -> str:
    return "\n".join(m.get("content", "") for m in messages)


class SimulatedProvider:
    def __init__(self, provider_id: str, name: str, models: dict):
        self.provider_id = provider_id
        self.name = name
        # models: {provider_model: {"price_in": Decimal, "price_out": Decimal}}
        self.models = models
        self.up = True
        self.calls = 0

    def prices(self, provider_model: str) -> tuple[Decimal, Decimal]:
        entry = self.models[provider_model]
        return entry["price_in"], entry["price_out"]

    def complete(self, provider_model: str, text: str, max_tokens: int) -> tuple[str, int]:
        """Return (content, completion_tokens). Deterministic in the
        provider, the model, and the prompt text. The completion length
        is derived from a hash of the prompt, then capped at max_tokens,
        so a completion can never exceed the caller's stated maximum."""
        self.calls += 1
        digest = hashlib.sha256(
            f"{self.provider_id}|{provider_model}|{text}".encode()
        ).hexdigest()
        target_words = 40 + int(digest[:4], 16) % 120
        header = (
            f"Simulated completion by {self.provider_id} model {provider_model}. "
            f"Request digest {digest[:8]}."
        )
        words = (header + " " + (_FILLER + " ") * 12).split()
        n = max(1, min(target_words, max_tokens))
        content = " ".join(words[:n])
        return content, count_tokens(content)
