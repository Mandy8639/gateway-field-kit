"""The spend ledger.

Every completed request writes exactly one entry: which key spent,
for which customer and team, on which logical model, served by which
provider model, how many tokens, and what it cost. Blocked, held, and
failed requests write nothing, so the ledger only ever records money
that actually moved. All money is Decimal, quantized to 6 places, so
totals are exact and reproducible.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.000001")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def cost_usd(tokens: int, price_per_1m: Decimal) -> Decimal:
    return money(Decimal(tokens) * price_per_1m / Decimal(1_000_000))


@dataclass
class LedgerEntry:
    seq: int
    ts: int
    key_id: str
    customer_id: str
    team: str
    logical_model: str
    provider: str
    provider_model: str
    prompt_tokens: int
    completion_tokens: int
    cost: Decimal
    failover: bool

    def to_dict(self) -> dict:
        return {
            "seq": self.seq,
            "ts": self.ts,
            "key_id": self.key_id,
            "customer_id": self.customer_id,
            "team": self.team,
            "logical_model": self.logical_model,
            "provider": self.provider,
            "provider_model": self.provider_model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_usd": str(self.cost),
            "failover": self.failover,
        }


class SpendLedger:
    def __init__(self):
        self.entries: list[LedgerEntry] = []
        self._seq = 0

    def add(self, **fields) -> LedgerEntry:
        self._seq += 1
        entry = LedgerEntry(seq=self._seq, **fields)
        self.entries.append(entry)
        return entry

    def _sum(self, entries) -> Decimal:
        return money(sum((e.cost for e in entries), Decimal("0")))

    def total_for_key(self, key_id: str) -> Decimal:
        return self._sum([e for e in self.entries if e.key_id == key_id])

    def total_for_team(self, customer_id: str, team: str) -> Decimal:
        return self._sum(
            [e for e in self.entries if e.customer_id == customer_id and e.team == team]
        )

    def total_for_customer(self, customer_id: str) -> Decimal:
        return self._sum([e for e in self.entries if e.customer_id == customer_id])

    def total_for_model(self, customer_id: str, logical_model: str) -> Decimal:
        return self._sum(
            [
                e
                for e in self.entries
                if e.customer_id == customer_id and e.logical_model == logical_model
            ]
        )

    def entries_for_key(self, key_id: str) -> list[dict]:
        return [e.to_dict() for e in self.entries if e.key_id == key_id]

    def entries_for_customer(self, customer_id: str) -> list[dict]:
        return [e.to_dict() for e in self.entries if e.customer_id == customer_id]
