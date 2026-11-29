"""llm-ledger report --usage usage.csv --prices prices.csv --by team [--format native|litellm] [--month 2026-11] [--csv out.csv]"""

from __future__ import annotations

import argparse
import csv
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .adapters import load_litellm
from .ledger import GROUPS, aggregate, load_prices, load_usage


def money(d: Decimal) -> str:
    return str(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="llm-ledger", description="The cost of LLM usage per team, user and application.")
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("report", help="cost per team, user, app, model or provider")
    r.add_argument("--usage", required=True, type=Path, help="usage records (CSV or JSON Lines)")
    r.add_argument(
        "--format",
        default="native",
        choices=["native", "litellm"],
        help="native records, or a LiteLLM spend logs export (JSON or JSON Lines)",
    )
    r.add_argument("--prices", required=True, type=Path, help="your price book (CSV or JSON Lines)")
    r.add_argument("--by", default="team", choices=GROUPS)
    r.add_argument("--month", help="only this month, YYYY-MM")
    r.add_argument("--csv", type=Path, help="also write the report to this CSV file")
    a = ap.parse_args(argv)

    try:
        usage = load_litellm(a.usage) if a.format == "litellm" else load_usage(a.usage)
        report = aggregate(usage, load_prices(a.prices), by=a.by, month=a.month)
    except (ValueError, KeyError, OSError) as e:
        print(f"llm-ledger: {e}", file=sys.stderr)
        return 2

    cur = report.currency or ""
    rows = sorted(report.rows.items(), key=lambda kv: kv[1].cost, reverse=True)
    width = max([len(a.by)] + [len(k) for k, _ in rows])
    print(f"{a.by:<{width}}  {'requests':>9}  {'input tok':>12}  {'output tok':>12}  {'cost ' + cur:>14}")
    for key, line in rows:
        print(f"{key:<{width}}  {line.requests:>9}  {line.input_tokens:>12}  {line.output_tokens:>12}  {money(line.cost):>14}")
    print(f"{'total':<{width}}  {'':>9}  {'':>12}  {'':>12}  {money(report.total):>14}")
    if report.unpriced:
        models = sorted({f"{u.provider}/{u.model}" for u in report.unpriced})
        print(f"\nunpriced: {len(report.unpriced)} records ({', '.join(models)}): add them to your price book", file=sys.stderr)

    if a.csv:
        with a.csv.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([a.by, "requests", "input_tokens", "output_tokens", "cached_input_tokens", "cost", "currency"])
            for key, line in rows:
                w.writerow(
                    [key, line.requests, line.input_tokens, line.output_tokens, line.cached_input_tokens, money(line.cost), cur]
                )
    return 1 if report.unpriced else 0


if __name__ == "__main__":
    raise SystemExit(main())
