"""Reconcile the ledger with the provider bill, month by month.

The bill is a FOCUS export (Azure Cost Management, AWS Data Exports, Google Cloud billing), or any CSV with the
FOCUS columns `ChargePeriodStart`, `BilledCost` (or `EffectiveCost`, with commitments amortized) and
`BillingCurrency`. Taxes, credits and adjustments are left out when the export has `ChargeCategory`. Filter it to your LLM services with
`--service`, matched against `ServiceName` (case ignored). The gap tells you whether the price book is right and
whether some traffic bypasses the gateway.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from .ledger import Price, Usage, cost_of, price_for
from .shared import SharedCost

HUNDRED = Decimal(100)


@dataclass(frozen=True)
class BillLine:
    month: str
    cost: Decimal
    currency: str


@dataclass(frozen=True)
class Gap:
    month: str
    ledger: Decimal
    bill: Decimal
    currency: str

    @property
    def gap_percent(self) -> Decimal | None:
        if self.bill == 0:
            return None
        return ((self.ledger - self.bill) / self.bill * HUNDRED).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


USAGE_CHARGES = ("usage", "purchase")


def load_bill(path: Path, service: str | None = None, cost_column: str = "BilledCost") -> list[BillLine]:
    """The bill lines of the usage itself: taxes, credits and adjustments (`ChargeCategory`) are left out."""
    text = Path(path).read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        raise ValueError(f"{path}: no bill lines")
    missing = {"ChargePeriodStart", cost_column, "BillingCurrency"} - rows[0].keys()
    if missing:
        raise ValueError(f"{path}: missing FOCUS columns {', '.join(sorted(missing))}")
    out = []
    for i, r in enumerate(rows, 2):
        if service and service.lower() not in (r.get("ServiceName") or "").lower():
            continue
        category = (r.get("ChargeCategory") or "").strip().lower()
        if category and category not in USAGE_CHARGES:
            continue
        try:
            cost = Decimal((r[cost_column] or "0").strip())
        except InvalidOperation:
            raise ValueError(f"{path}, line {i}: {cost_column} is not a number") from None
        out.append(BillLine(r["ChargePeriodStart"].strip()[:7], cost, r["BillingCurrency"].strip().upper()))
    return out


def reconcile(
    records: list[Usage],
    prices: list[Price],
    bill: list[BillLine],
    month: str | None = None,
    shared: list[SharedCost] | None = None,
) -> list[Gap]:
    """Ledger and bill totals per month, shared costs (provisioned throughput, fixed fees) added to the ledger.
    Unpriced records raise: a gap computed without them would mislead."""
    shared = shared or []
    if month:
        records = [u for u in records if u.day.startswith(month)]
        bill = [b for b in bill if b.month == month]
        shared = [s for s in shared if s.month == month]
    ledger: dict[str, Decimal] = defaultdict(Decimal)
    currencies = set()
    unpriced = 0
    for u in records:
        p = price_for(u, prices)
        if p is None:
            unpriced += 1
            continue
        currencies.add(p.currency)
        ledger[u.day[:7]] += cost_of(u, p)
    if unpriced:
        raise ValueError(f"{unpriced} unpriced records: add their models to the price book before reconciling")
    for s in shared:
        currencies.add(s.currency)
        ledger[s.month] += s.amount
    if len(currencies) > 1:
        raise ValueError(f"mixed currency in the price book or the shared costs ({', '.join(sorted(currencies))})")
    billed: dict[str, Decimal] = defaultdict(Decimal)
    for b in bill:
        currencies.add(b.currency)
        billed[b.month] += b.cost
    if len(currencies) > 1:
        raise ValueError(f"the ledger and the bill use different currencies ({', '.join(sorted(currencies))})")
    currency = currencies.pop() if currencies else ""
    return [Gap(m, ledger[m], billed[m], currency) for m in sorted(ledger.keys() | billed.keys())]
