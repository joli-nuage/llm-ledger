"""Shared costs: what the bill charges but no request carries (provisioned throughput, reserved capacity, a
platform's fixed fee). Each one is split between the groups of the report in proportion to their cost that month,
on one provider if the line names it. Shares are rounded to the cent and always add up to the amount.

The file, CSV or JSON Lines: `month` (YYYY-MM), `label`, `amount`, `currency`, and `provider` (optional).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path

from .ledger import _records

MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
CENT = Decimal("0.01")


def check_month(month: str, where: str = "--month") -> str:
    if not MONTH.match(month):
        raise ValueError(f"{where}: a month is YYYY-MM, got {month!r}")
    return month


@dataclass(frozen=True)
class SharedCost:
    month: str
    label: str
    amount: Decimal
    currency: str
    provider: str  # "" for every provider


@dataclass(frozen=True)
class Share:
    month: str
    label: str
    provider: str
    group: str
    amount: Decimal  # rounded to the cent


def load_shared(path: Path) -> list[SharedCost]:
    out = []
    for i, r in enumerate(_records(Path(path)), 1):
        where = f"{path}, line {i}"
        month = check_month(str(r.get("month") or "").strip(), where)
        try:
            amount = Decimal(str(r.get("amount") if r.get("amount") is not None else "").strip())
        except InvalidOperation:
            raise ValueError(f"{where}: amount is not a number") from None
        if not amount.is_finite() or amount < 0:
            raise ValueError(f"{where}: a shared cost is a finite amount, zero or more")
        currency = str(r.get("currency") or "").strip().upper()
        if not currency:
            raise ValueError(f"{where}: no currency")
        label = str(r.get("label") or "shared").strip()
        out.append(SharedCost(month, label, amount, currency, str(r.get("provider") or "").strip()))
    return out


def _split(amount: Decimal, weights: dict[str, Decimal]) -> dict[str, Decimal]:
    """Cents in proportion to the weights; the cents left over go to the largest remainders."""
    total = sum(weights.values(), Decimal(0))
    exact = {g: amount * w / total for g, w in weights.items()}
    shares = {g: v.quantize(CENT, rounding=ROUND_DOWN) for g, v in exact.items()}
    left = int(((amount.quantize(CENT) - sum(shares.values(), Decimal(0))) / CENT).to_integral_value())
    for g in sorted(exact, key=lambda g: (exact[g] - shares[g], weights[g]), reverse=True)[:left]:
        shares[g] += CENT
    return shares


def allocate(
    shared: list[SharedCost],
    costs: dict[str, dict[str, Decimal]],
    costs_by_provider: dict[tuple[str, str], dict[str, Decimal]] | None = None,
) -> list[Share]:
    """The share of each group, per shared line. `costs`: month -> group -> priced cost; `costs_by_provider`: the
    same per (month, provider in lower case), for the lines that name a provider. A line no usage can carry is refused."""
    out = []
    for s in shared:
        if s.provider:
            base = (costs_by_provider or {}).get((s.month, s.provider.lower()), {})
        else:
            base = costs.get(s.month, {})
        base = {g: c for g, c in base.items() if c > 0}
        if not base:
            scope = f" on provider {s.provider!r}" if s.provider else ""
            raise ValueError(f"no priced usage in {s.month}{scope} to carry the shared cost {s.label!r}")
        for group, amount in _split(s.amount, base).items():
            out.append(Share(s.month, s.label, s.provider, group, amount))
    return out
