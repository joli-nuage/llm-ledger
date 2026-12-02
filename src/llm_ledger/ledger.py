"""Price LLM usage records with your own price book and add them up per team, user or application."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

MILLION = Decimal(1_000_000)
GROUPS = ("team", "user", "app", "agent", "model", "provider")


@dataclass(frozen=True)
class Price:
    provider: str
    model: str
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cached_input_per_mtok: Decimal | None
    currency: str
    valid_from: str  # ISO date, inclusive
    cache_write_per_mtok: Decimal | None = None  # writing to the provider's prompt cache; defaults to the input price

    @classmethod
    def from_record(cls, r: dict) -> Price:
        def opt(key: str) -> str:
            v = r.get(key)
            return "" if v is None else str(v).strip()

        cached, write = opt("cached_input_per_mtok"), opt("cache_write_per_mtok")
        return cls(
            provider=r["provider"].strip(),
            model=r["model"].strip(),
            input_per_mtok=Decimal(str(r["input_per_mtok"]).strip()),
            output_per_mtok=Decimal(str(r["output_per_mtok"]).strip()),
            cached_input_per_mtok=Decimal(cached) if cached else None,
            currency=r["currency"].strip().upper(),
            valid_from=r["valid_from"].strip()[:10],
            cache_write_per_mtok=Decimal(write) if write else None,
        )


@dataclass(frozen=True)
class Usage:
    timestamp: str
    user: str
    team: str
    app: str
    provider: str
    model: str
    input_tokens: int  # all input tokens, cached and cache-written ones included
    output_tokens: int
    cached_input_tokens: int = 0  # read from the provider's prompt cache
    cache_write_input_tokens: int = 0  # written to the provider's prompt cache
    requests: int = 1  # an aggregated record (an OpenTelemetry metric point) may stand for several requests, or none
    agent: str = "unknown"  # the AI agent that made the call, when the source says it

    @classmethod
    def from_record(cls, r: dict) -> Usage:
        def n(key: str) -> int:
            v = r.get(key)
            return int(v) if v not in (None, "") else 0

        u = cls(
            timestamp=str(r["timestamp"]).strip(),
            user=str(r.get("user") or "unknown").strip(),
            team=str(r.get("team") or "unknown").strip(),
            app=str(r.get("app") or "unknown").strip(),
            provider=str(r["provider"]).strip(),
            model=str(r["model"]).strip(),
            input_tokens=n("input_tokens"),
            output_tokens=n("output_tokens"),
            cached_input_tokens=n("cached_input_tokens"),
            cache_write_input_tokens=n("cache_write_input_tokens"),
            agent=str(r.get("agent") or "unknown").strip() or "unknown",
        )
        if min(u.input_tokens, u.output_tokens, u.cached_input_tokens, u.cache_write_input_tokens) < 0:
            raise ValueError(f"negative token count in record at {u.timestamp}")
        if u.cached_input_tokens + u.cache_write_input_tokens > u.input_tokens:
            raise ValueError(f"cached and cache-written tokens exceed input_tokens in record at {u.timestamp}")
        return u

    @property
    def day(self) -> str:
        return self.timestamp[:10]


@dataclass
class Line:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    cache_write_input_tokens: int = 0
    cost: Decimal = Decimal(0)


@dataclass
class Report:
    by: str
    currency: str | None
    rows: dict[str, Line] = field(default_factory=dict)
    unpriced: list[Usage] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum((line.cost for line in self.rows.values()), Decimal(0))


def price_for(u: Usage, prices: list[Price]) -> Price | None:
    """The price in force on the record's date: the latest valid_from on or before it."""
    candidates = [p for p in prices if p.provider == u.provider and p.model == u.model and p.valid_from <= u.day]
    return max(candidates, key=lambda p: p.valid_from) if candidates else None


def cost_of(u: Usage, p: Price) -> Decimal:
    cached_rate = p.input_per_mtok if p.cached_input_per_mtok is None else p.cached_input_per_mtok
    write_rate = p.input_per_mtok if p.cache_write_per_mtok is None else p.cache_write_per_mtok
    fresh = u.input_tokens - u.cached_input_tokens - u.cache_write_input_tokens
    return (
        Decimal(fresh) * p.input_per_mtok
        + Decimal(u.cached_input_tokens) * cached_rate
        + Decimal(u.cache_write_input_tokens) * write_rate
        + Decimal(u.output_tokens) * p.output_per_mtok
    ) / MILLION


def aggregate(records: list[Usage], prices: list[Price], by: str = "team", month: str | None = None) -> Report:
    if by not in GROUPS:
        raise ValueError(f"cannot group by {by!r}: choose one of {', '.join(GROUPS)}")
    report = Report(by=by, currency=None)
    for u in records:
        if month and not u.day.startswith(month):
            continue
        p = price_for(u, prices)
        if p is None:
            report.unpriced.append(u)
            continue
        if report.currency is None:
            report.currency = p.currency
        elif report.currency != p.currency:
            raise ValueError(
                f"mixed currency in the price book ({report.currency} and {p.currency}): convert it to one currency first"
            )
        line = report.rows.setdefault(getattr(u, by), Line())
        line.requests += u.requests
        line.input_tokens += u.input_tokens
        line.output_tokens += u.output_tokens
        line.cached_input_tokens += u.cached_input_tokens
        line.cache_write_input_tokens += u.cache_write_input_tokens
        line.cost += cost_of(u, p)
    return report


def _records(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")  # a CSV saved by Excel starts with a BOM
    if path.suffix.lower() in (".jsonl", ".ndjson"):
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return list(csv.DictReader(text.splitlines()))


def load_prices(path: Path) -> list[Price]:
    return [Price.from_record(r) for r in _records(Path(path))]


def load_usage(path: Path) -> list[Usage]:
    return [Usage.from_record(r) for r in _records(Path(path))]
