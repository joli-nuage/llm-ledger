"""llm-ledger report | reconcile: the cost of LLM usage per team, user and application, and its gap with the bill.

    llm-ledger report --usage usage.csv --prices prices.csv --by team [--format F] [--month 2026-11] [--csv out.csv]
                      [--focus focus.csv]
    llm-ledger reconcile --usage usage.csv --prices prices.csv --bill focus_export.csv [--format F] [--service openai]
                      [--tolerance 2]

F: native (default), litellm, otel (OTLP JSON spans or token usage metrics), bedrock (model invocation logs).
Repeat --usage to put several sources in one ledger, each as F:PATH (litellm:spend.json --usage bedrock:logs.jsonl).
A file given twice counts twice.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .adapters import load_litellm
from .bedrock import load_bedrock
from .focus import COLUMNS, focus_rows, shared_focus_rows
from .ledger import GROUPS, Price, Usage, aggregate, cost_of, load_prices, load_usage, price_for
from .otel import load_otel
from .reconcile import load_bill, reconcile
from .shared import Share, SharedCost, allocate, check_month, load_shared

LOADERS: dict[str, Callable[[Path], list[Usage]]] = {
    "native": load_usage,
    "litellm": load_litellm,
    "otel": load_otel,
    "bedrock": load_bedrock,
}


def parse_source(spec: str, default: str) -> tuple[str, Path]:
    """`litellm:spend.json` reads spend.json as LiteLLM; a path without a known format prefix uses `--format`."""
    head, sep, tail = spec.partition(":")
    if sep and head in LOADERS:
        if not tail:
            raise ValueError(f"{spec}: no file after the format")
        return head, Path(tail)
    if sep and re.fullmatch(r"[A-Za-z][\w-]+", head):  # a format name, misspelled (C:/ stays a path)
        raise ValueError(f"{spec}: unknown format {head!r}; choose one of {', '.join(LOADERS)}")
    return default, Path(spec)


def load_sources(specs: list[str], default: str) -> list[Usage]:
    """One ledger from several sources: each gateway, cloud or file is read with its own format."""
    records: list[Usage] = []
    for spec in specs:
        fmt, path = parse_source(spec, default)
        try:
            records.extend(LOADERS[fmt](path))
        except OSError as e:
            raise ValueError(f"{spec}: {e.strerror or e}") from None
        except ValueError as e:
            raise ValueError(f"{spec}: {e}") from None
    return records


def money(d: Decimal) -> str:
    return str(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _inputs(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--usage",
        required=True,
        action="append",
        help="usage records or a gateway export; repeat it to put several gateways and clouds in one ledger, "
        "each as FORMAT:PATH (litellm:spend.json, otel:metrics.jsonl, bedrock:invocations.jsonl); a file given twice counts twice",
    )
    p.add_argument(
        "--format",
        default="native",
        choices=list(LOADERS),
        help="the format of the --usage files without a FORMAT: prefix: native records (CSV or JSON Lines), "
        "a LiteLLM spend logs export, an OpenTelemetry OTLP JSON export, or Amazon Bedrock model invocation logs",
    )
    p.add_argument("--prices", required=True, type=Path, help="your price book (CSV or JSON Lines)")


def _shares(usage: list[Usage], prices: list[Price], by: str, shared: list[SharedCost], currency: str | None) -> list[Share]:
    costs: dict[str, dict[str, Decimal]] = {}
    by_provider: dict[tuple[str, str], dict[str, Decimal]] = {}
    for u in usage:
        p = price_for(u, prices)
        if p is None:
            continue
        c, key, month = cost_of(u, p), getattr(u, by), u.day[:7]
        costs.setdefault(month, {}).setdefault(key, Decimal(0))
        costs[month][key] += c
        provider = (month, u.provider.lower())
        by_provider.setdefault(provider, {}).setdefault(key, Decimal(0))
        by_provider[provider][key] += c
    for s in shared:
        if currency and s.currency != currency:
            raise ValueError(f"shared cost {s.label!r} is in {s.currency}, the report in {currency}")
    return allocate(shared, costs, by_provider)


def _report(a: argparse.Namespace) -> int:
    usage = load_sources(a.usage, a.format)
    if a.month:
        check_month(a.month)
        usage = [u for u in usage if u.day.startswith(a.month)]
    prices = load_prices(a.prices)
    report = aggregate(usage, prices, by=a.by)
    shared = load_shared(a.shared) if a.shared else []
    if a.month:
        shared = [s for s in shared if s.month == a.month]
    shares = _shares(usage, prices, a.by, shared, report.currency)
    for sh in shares:
        report.rows[sh.group].cost += sh.amount

    cur = report.currency or ""
    rows = sorted(report.rows.items(), key=lambda kv: kv[1].cost, reverse=True)
    width = max([len(a.by)] + [len(k) for k, _ in rows])
    print(f"{a.by:<{width}}  {'requests':>9}  {'input tok':>12}  {'output tok':>12}  {'cost ' + cur:>14}")
    for key, line in rows:
        print(f"{key:<{width}}  {line.requests:>9}  {line.input_tokens:>12}  {line.output_tokens:>12}  {money(line.cost):>14}")
    print(f"{'total':<{width}}  {'':>9}  {'':>12}  {'':>12}  {money(report.total):>14}")
    if shared:
        labels = ", ".join(f"{s.label} {s.month} {money(s.amount)} {s.currency}" for s in shared)
        print(f"\nshared costs included, split by cost: {labels}")
    if report.unpriced:
        models = sorted({f"{u.provider}/{u.model}" for u in report.unpriced})
        print(
            f"\nunpriced: {len(report.unpriced)} records ({', '.join(models)}): add them to your price book",
            file=sys.stderr,
        )

    if a.csv:
        with a.csv.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(
                [a.by, "requests", "input_tokens", "output_tokens", "cached_input_tokens", "cache_write_input_tokens"]
                + ["cost", "currency"]
            )
            for key, line in rows:
                w.writerow(
                    [key, line.requests, line.input_tokens, line.output_tokens, line.cached_input_tokens]
                    + [line.cache_write_input_tokens, money(line.cost), cur]
                )
    if a.focus:
        with a.focus.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows(focus_rows(usage, prices, by=a.by))
            w.writerows(shared_focus_rows(shares, a.by, cur))
    return 1 if report.unpriced else 0


def _reconcile(a: argparse.Namespace) -> int:
    if a.tolerance < 0:
        raise ValueError("--tolerance must be zero or more")
    bill = load_bill(a.bill, service=a.service, cost_column=a.cost_column)
    if a.month:
        check_month(a.month)
    shared = load_shared(a.shared) if a.shared else []
    gaps = reconcile(load_sources(a.usage, a.format), load_prices(a.prices), bill, month=a.month, shared=shared)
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
    r.add_argument(
        "--shared",
        type=Path,
        help="shared costs (provisioned throughput, fixed fees) to split by cost: month,label,amount,currency,provider",
    )
    c = sub.add_parser("reconcile", help="the ledger against the provider bill (a FOCUS export), month by month")
    _inputs(c)
    c.add_argument("--bill", required=True, type=Path, help="the provider bill as a FOCUS CSV export")
    c.add_argument("--service", help="keep only bill lines whose ServiceName contains this text")
    c.add_argument("--tolerance", type=float, default=2.0, help="the accepted gap, in percent (default 2)")
    c.add_argument("--month", help="only this month, YYYY-MM")
    c.add_argument("--shared", type=Path, help="shared costs the bill carries but no request does (as for report)")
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
