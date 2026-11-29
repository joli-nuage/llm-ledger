"""Allocation rows in FOCUS columns, for finance to load next to the rest of the cloud bill.

One row per month, allocation key (the team, user or app), provider and model. The standard FOCUS columns carry the
period, the cost (BilledCost and EffectiveCost, equal: the ledger has no commitments to amortize), the currency
and the consumed tokens (input and output together); the allocation itself is in `Tags` and in the custom columns
`x_AllocationKey` and `x_AllocationValue` (FOCUS reserves the `x_` prefix for them).
"""

from __future__ import annotations

import json
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from .ledger import GROUPS, Price, Usage, cost_of, price_for

COLUMNS = [
    "ChargePeriodStart",
    "ChargePeriodEnd",
    "BillingCurrency",
    "BilledCost",
    "EffectiveCost",
    "ConsumedQuantity",
    "ConsumedUnit",
    "ProviderName",
    "ServiceCategory",
    "SkuId",
    "Tags",
    "x_AllocationKey",
    "x_AllocationValue",
    "x_Requests",
]


def _next_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y + (m == 12)}-{1 if m == 12 else m + 1:02d}"


def focus_rows(records: list[Usage], prices: list[Price], by: str = "team") -> list[dict[str, str]]:
    if by not in GROUPS:
        raise ValueError(f"cannot group by {by!r}: choose one of {', '.join(GROUPS)}")
    cost: dict[tuple[str, str, str, str], Decimal] = defaultdict(Decimal)
    tokens: dict[tuple[str, str, str, str], int] = defaultdict(int)
    requests: dict[tuple[str, str, str, str], int] = defaultdict(int)
    currency: dict[tuple[str, str, str, str], str] = {}
    for u in records:
        p = price_for(u, prices)
        if p is None:
            continue  # the report lists unpriced records; an allocation row never shows them as zero
        k = (u.day[:7], getattr(u, by), u.provider, u.model)
        cost[k] += cost_of(u, p)
        tokens[k] += u.input_tokens + u.output_tokens
        requests[k] += u.requests
        currency[k] = p.currency
    rows = []
    for k in sorted(cost):
        month, value, provider, model = k
        rows.append(
            {
                "ChargePeriodStart": f"{month}-01T00:00:00Z",
                "ChargePeriodEnd": f"{_next_month(month)}-01T00:00:00Z",
                "BillingCurrency": currency[k],
                "BilledCost": str(cost[k].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                "EffectiveCost": str(cost[k].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                "ConsumedQuantity": str(tokens[k]),
                "ConsumedUnit": "Tokens",
                "ProviderName": provider,
                "ServiceCategory": "AI and Machine Learning",
                "SkuId": model,
                "Tags": json.dumps({by: value}, ensure_ascii=False),
                "x_AllocationKey": by,
                "x_AllocationValue": value,
                "x_Requests": str(requests[k]),
            }
        )
    return rows
