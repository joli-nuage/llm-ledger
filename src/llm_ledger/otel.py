"""OpenTelemetry GenAI input: spans and token usage metrics, exported as OTLP JSON.

One adapter for every gateway that follows the OpenTelemetry GenAI semantic conventions: Azure AI Gateway and
Azure API Management, Langfuse, and the OpenTelemetry instrumentations of the provider SDKs. Accepts an OTLP JSON
export (`resourceSpans` or `resourceMetrics`) or the collector's file exporter (one export per line).

Token usage metrics: delta points are added up; cumulative points (the OTLP default) count once per series, at
their latest value, so export one month at a time or use delta temporality.

Who spent it is read from the span or data point attributes, then from the resource attributes:
team `team.id`, `team` or `cost_center`; user `user.id` or `enduser.id`; app `app`, else `service.name`;
agent `gen_ai.agent.name`, else `gen_ai.agent.id`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._common import read_json_documents, whole
from .ledger import Usage

TEAM_KEYS = ("team.id", "team", "cost_center")
USER_KEYS = ("user.id", "enduser.id")
APP_KEYS = ("app", "service.name")
AGENT_KEYS = ("gen_ai.agent.name", "gen_ai.agent.id")
TOKEN_METRICS = ("gen_ai.client.token.usage",)


def _value(v: dict[str, Any]) -> Any:
    for k in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if k in v:
            return v[k]
    return None


def _attrs(items: Any) -> dict[str, Any]:
    if not isinstance(items, list):
        return {}
    return {a["key"]: _value(a.get("value") or {}) for a in items if isinstance(a, dict) and "key" in a}


def _first(attrs: dict[str, Any], keys: tuple[str, ...]) -> str:
    for k in keys:
        v = attrs.get(k)
        if v not in (None, ""):
            return str(v)
    return ""


def _iso(nanos: Any, where: str) -> str:
    if nanos in (None, "", "0", 0):
        raise ValueError(f"no timestamp in {where}")
    try:
        seconds = int(nanos) / 1e9
    except (TypeError, ValueError):
        raise ValueError(f"bad timestamp in {where}") from None
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _usage(a: dict[str, Any], timestamp: str, inp: int, out: int, cached: int = 0, requests: int = 1) -> Usage:
    return Usage(
        timestamp=timestamp,
        user=_first(a, USER_KEYS) or "unknown",
        team=_first(a, TEAM_KEYS) or "unassigned",
        app=_first(a, APP_KEYS) or "unknown",
        provider=_first(a, ("gen_ai.provider.name", "gen_ai.system")) or "unknown",
        model=_first(a, ("gen_ai.request.model", "gen_ai.response.model")),
        input_tokens=inp,
        output_tokens=out,
        cached_input_tokens=cached,
        requests=requests,
        agent=_first(a, AGENT_KEYS) or "unknown",
    )


def _from_span(s: dict[str, Any], resource: dict[str, Any]) -> Usage | None:
    a = {**resource, **_attrs(s.get("attributes"))}
    tokens_in = a.get("gen_ai.usage.input_tokens", a.get("gen_ai.usage.prompt_tokens"))
    tokens_out = a.get("gen_ai.usage.output_tokens", a.get("gen_ai.usage.completion_tokens"))
    if tokens_in is None and tokens_out is None:
        return None  # not a model call
    where = f"span {s.get('name', '?')}"
    u = _usage(
        a,
        _iso(s.get("startTimeUnixNano"), where),
        whole(tokens_in, "input tokens", where),
        whole(tokens_out, "output tokens", where),
        whole(a.get("gen_ai.usage.cache_read.input_tokens"), "cached input tokens", where),
    )
    if u.cached_input_tokens > u.input_tokens:
        raise ValueError(f"cached input tokens exceed input tokens in {where}")
    return u


def _from_point(p: dict[str, Any], resource: dict[str, Any], metric: str, delta: bool) -> Usage | None:
    a = {**resource, **_attrs(p.get("attributes"))}
    kind = a.get("gen_ai.token.type")
    if kind not in ("input", "output"):
        return None
    where = f"metric {metric}"
    total = p["sum"] if "sum" in p else p.get("asInt", p.get("asDouble"))
    tokens = whole(total, f"{kind} tokens", where)
    # a delta point is dated by the start of its interval (an interval ending on the 1st at 00:00 is last month's)
    when = (p.get("startTimeUnixNano") or p.get("timeUnixNano")) if delta else p.get("timeUnixNano")
    return _usage(
        a,
        _iso(when, where),
        tokens if kind == "input" else 0,
        tokens if kind == "output" else 0,
        requests=whole(p.get("count"), "count", where) if kind == "input" else 0,
    )


def _list(doc: dict[str, Any], key: str) -> list[Any]:
    v = doc.get(key, [])
    if not isinstance(v, list):
        raise ValueError(f"{key} is not a list")  # noqa: TRY004 (bad input data)
    return v


def load_otel(path: Path) -> list[Usage]:
    """Usage records from an OTLP JSON export of spans or of token usage metrics (not both: one call would count twice).

    Spans with the same `gen_ai.response.id` count once (a gateway span and the SDK span of one call). Delta metric
    points add up. Cumulative points (the OTLP default) carry the running total of their series: across the whole
    file, only the latest point of each series counts.
    """
    spans: list[Usage] = []
    seen_responses: set[str] = set()
    delta_points: list[Usage] = []
    latest: dict[str, tuple[int, dict[str, Any], dict[str, Any], str]] = {}
    kinds = set()
    for doc in read_json_documents(path):
        if not isinstance(doc, dict) or not ({"resourceSpans", "resourceMetrics"} & doc.keys()):
            raise ValueError(f"{path}: expected an OTLP JSON export (resourceSpans or resourceMetrics)")
        for rs in _list(doc, "resourceSpans"):
            resource = _attrs((rs.get("resource") or {}).get("attributes"))
            for ss in rs.get("scopeSpans") or []:
                for sp in ss.get("spans") or []:
                    u = _from_span(sp, resource)
                    if not u:
                        continue
                    kinds.add("spans")
                    rid = _attrs(sp.get("attributes")).get("gen_ai.response.id")
                    if rid:
                        if rid in seen_responses:
                            continue
                        seen_responses.add(str(rid))
                    spans.append(u)
        for rm in _list(doc, "resourceMetrics"):
            res_items = (rm.get("resource") or {}).get("attributes")
            resource = _attrs(res_items)
            for sm in rm.get("scopeMetrics") or []:
                for m in sm.get("metrics") or []:
                    if m.get("name") not in TOKEN_METRICS:
                        continue
                    kinds.add("metrics")
                    body = m.get("histogram") or m.get("sum") or {}
                    delta = body.get("aggregationTemporality") in (1, "AGGREGATION_TEMPORALITY_DELTA")
                    for pt in body.get("dataPoints") or []:
                        if not isinstance(pt, dict):
                            continue
                        if delta:
                            u = _from_point(pt, resource, m["name"], delta=True)
                            if u:
                                delta_points.append(u)
                            continue
                        key = json.dumps(
                            [resource, m["name"], _attrs(pt.get("attributes")), pt.get("startTimeUnixNano")],
                            sort_keys=True,
                            default=str,
                        )
                        at = int(pt.get("timeUnixNano") or 0)
                        if key not in latest or at >= latest[key][0]:
                            latest[key] = (at, pt, resource, m["name"])
    if len(kinds) > 1:
        raise ValueError(f"{path}: both spans and token usage metrics: they describe the same calls, export one or the other")
    cumulative = [_from_point(pt, res, name, delta=False) for _, pt, res, name in latest.values()]
    return spans + delta_points + [u for u in cumulative if u]
