"""llm-ledger report | reconcile: the cost of LLM usage per team, user and application, and its gap with the bill.

    llm-ledger report --usage usage.csv --prices prices.csv --by team [--format F] [--month 2026-11] [--csv out.csv]
                      [--focus focus.csv]
    llm-ledger reconcile --usage usage.csv --prices prices.csv --bill focus_export.csv [--format F] [--service openai]
                      [--tolerance 2]

F: native (default), litellm, otel (OTLP JSON spans or token usage metrics), bedrock (model invocation logs).
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .adapters import load_litellm
from .bedrock import load_bedrock
from .focus import COLUMNS, focus_rows
from .ledger import GROUPS, Usage, aggregate, load_prices, load_usage
from .otel import load_otel
from .reconcile import load_bill, reconcile

LOADERS: dict[str, Callable[[Path], list[Usage]]] = {
    "native": load_usage,
    "litellm": load_litellm,
    "otel": load_otel,
    "bedrock": load_bedrock,
}


def money(d: Decimal) -> str:
    return str(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _inputs(p: argparse.ArgumentParser) -> None:
    p.add_argument("--usage", required=True, type=Path, help="usage records or a gateway export")
    p.add_argument(
        "--format",
        default="native",
        choices=list(LOADERS),
        help="native records (CSV or JSON Lines), a LiteLLM spend logs export, an OpenTelemetry OTLP JSON export, "
        "or Amazon Bedrock model invocation logs",
    )
    p.add_argument("--prices", required=True, type=Path, help="your price book (CSV or JSON Lines)")


def _report(a: argparse.Namespace) -> int:
    usage = LOADERS[a.format](a.usage)
    if a.month:
        usage = [u for u in usage if u.day.startswith(a.month)]
    prices = load_prices(a.prices)
    report = aggregate(usage, prices, by=a.by)

    cur = report.currency or ""
    rows = sorted(report.rows.items(), key=lambda kv: kv[1].cost, reverse=True)
    width = max([len(a.by)] + [len(k) for k, _ in rows])
    print(f"{a.by:<{width}}  {'requests':>9}  {'input tok':>12}  {'output tok':>12}  {'cost ' + cur:>14}")
    for key, line in rows:
        print(f"{key:<{width}}  {line.requests:>9}  {line.input_tokens:>12}  {line.output_tokens:>12}  {money(line.cost):>14}")
    print(f"{'total':<{width}}  {'':>9}  {'':>12}  {'':>12}  {money(report.total):>14}")
    if report.unpriced:
        models = sorted({f"{u.provider}/{u.model}" for u in report.unpriced})
        print(
            f"\nunpriced: {len(report.unpriced)} records ({', '.join(models)}): add them to your price book",
            file=sys.stderr,
        )

    if a.csv:
        with a.csv.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([a.by, "requests", "input_tokens", "output_tokens", "cached_input_tokens", "cost", "currency"])
            for key, line in rows:
                w.writerow(
                    [key, line.requests, line.input_tokens, line.output_tokens, line.cached_input_tokens]
                    + [money(line.cost), cur]
                )
    if a.focus:
        with a.focus.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows(focus_rows(usage, prices, by=a.by))
    return 1 if report.unpriced else 0


def _reconcile(a: argparse.Namespace) -> int:
    if a.tolerance < 0:
        raise ValueError("--tolerance must be zero or more")
    bill = load_bill(a.bill, service=a.service, cost_column=a.cost_column)
    gaps = reconcile(LOADERS[a.format](a.usage), load_prices(a.prices), bill, month=a.month)
    tolerance = Decimal(str(a.tolerance)).normalize()
    cur = gaps[0].currency if gaps else ""
    print(f"{'month':<8}  {'ledger ' + cur:>14}  {'bill ' + cur:>14}  {'gap':>10}")
    ok = True
    for g in gaps:
        pct = g.gap_percent
        within = pct is not None and abs(pct) <= tolerance
        ok = ok and within
        shown = f"{pct} %" if pct is not None else "no bill"
        print(f"{g.month:<8}  {money(g.ledger):>14}  {money(g.bill):>14}  {shown:>10}  {'ok' if within else 'CHECK'}")
    if not ok:
        print(
            f"\nbeyond {tolerance} %: check the price book, and look for traffic that bypasses the gateway",
            file=sys.stderr,
        )
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="llm-ledger", description="The cost of LLM usage per team, user and application.")
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("report", help="cost per team, user, app, model or provider")
    _inputs(r)
    r.add_argument("--by", default="team", choices=GROUPS)
    r.add_argument("--month", help="only this month, YYYY-MM")
    r.add_argument("--csv", type=Path, help="also write the report to this CSV file")
    r.add_argument("--focus", type=Path, help="also write allocation rows in FOCUS columns to this CSV file")
    c = sub.add_parser("reconcile", help="the ledger against the provider bill (a FOCUS export), month by month")
    _inputs(c)
    c.add_argument("--bill", required=True, type=Path, help="the provider bill as a FOCUS CSV export")
    c.add_argument("--service", help="keep only bill lines whose ServiceName contains this text")
    c.add_argument("--tolerance", type=float, default=2.0, help="the accepted gap, in percent (default 2)")
    c.add_argument("--month", help="only this month, YYYY-MM")
    c.add_argument(
        "--cost-column",
        default="BilledCost",
        choices=["BilledCost", "EffectiveCost"],
        help="the bill column to compare (EffectiveCost with amortized commitments)",
    )
    a = ap.parse_args(argv)

    try:
        return _report(a) if a.command == "report" else _reconcile(a)
    except (ValueError, KeyError, OSError) as e:
        print(f"llm-ledger: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
