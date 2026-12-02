"""Monthly budgets per team, user, app or agent, checked against one ledger that spans every gateway and cloud.

Each gateway can cap its own traffic (Azure AI Gateway, Amazon Bedrock Gateway, LiteLLM). A team that uses two of
them has two half-budgets and no total. The budget file is one line per group:

    by,name,amount,currency
    team,search,2000,EUR
    agent,triage,300,EUR

Spending is rounded to the cent before the check. A group at 80 % of its budget or more is `near`; beyond 100 % it
is `OVER`, and the command exits with code 1. Only the dimensions named in the file are checked.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .ledger import GROUPS, _records

NEAR = Decimal(80)


@dataclass(frozen=True)
class Budget:
    by: str
    name: str
    amount: Decimal
    currency: str


def load_budgets(path: Path) -> list[Budget]:
    budgets: list[Budget] = []
    seen: set[tuple[str, str]] = set()
    for i, r in enumerate(_records(Path(path)), start=1):
        if not isinstance(r, dict):
            raise ValueError(f"budget {i}: expected an object with by, name, amount and currency")  # noqa: TRY004
        by = str(r.get("by") or "").strip()
        name = str(r.get("name") or "").strip()
        if by not in GROUPS:
            raise ValueError(f"budget {i}: cannot group by {by!r}: choose one of {', '.join(GROUPS)}")
        if not name:
            raise ValueError(f"budget {i}: no name")
        try:
            amount = Decimal(str(r.get("amount")).strip())
        except (InvalidOperation, AttributeError):
            raise ValueError(f"budget {i}: the amount {r.get('amount')!r} is not a number") from None
        if not amount.is_finite():
            raise ValueError(f"budget {i}: the amount {r.get('amount')!r} is not a number")
        if amount < 0:
            raise ValueError(f"budget {i}: negative amount")
        if amount.adjusted() > 15:
            raise ValueError(f"budget {i}: the amount {r.get('amount')!r} is too large")
        amount = abs(amount)  # -0 is 0
        if (by, name) in seen:
            raise ValueError(f"budget {i}: {by} {name!r} has a budget twice")
        seen.add((by, name))
        currency = str(r.get("currency") or "").strip().upper()
        if not currency:
            raise ValueError(f"budget {i}: no currency")
        budgets.append(Budget(by=by, name=name, amount=amount, currency=currency))
    return budgets


def used_percent(spent: Decimal, amount: Decimal) -> Decimal | None:
    if amount == 0:
        return None
    return (spent * 100 / amount).quantize(Decimal("0.01"))


def status(spent: Decimal, amount: Decimal) -> str:
    if spent > amount:
        return "OVER"
    pct = used_percent(spent, amount)
    return "near" if pct is not None and pct >= NEAR else "ok"
