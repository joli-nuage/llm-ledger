"""Gateway adapters: turn a gateway's own usage export into LLM Ledger usage records.

LiteLLM: the per-request spend logs (`/spend/logs/v2`, `/spend/logs?summarize=false` or the `LiteLLM_SpendLogs`
table), exported as a JSON array, the paginated `{"data": [...]}` wrapper or JSON Lines. The daily summaries of
`/spend/logs` (its default) carry no per-request tokens and are rejected. LiteLLM's own `spend` field is ignored on
purpose: the ledger prices every record with your contractual price book. Responses served from LiteLLM's own cache
(`cache_hit`) cost nothing at the provider and are skipped.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .ledger import Usage

UNASSIGNED_TEAM = "unassigned"
UNKNOWN = "unknown"


def _as_obj(v: Any) -> Any:
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def _first(*values: Any) -> str:
    for v in values:
        if v not in (None, ""):
            return str(v)
    return ""


def _tokens(r: dict[str, Any], key: str) -> int:
    v = r.get(key)
    if v in (None, ""):
        return 0
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{key} is not a number in record {r.get('request_id', '?')}") from None
    if not math.isfinite(n) or n != int(n):
        raise ValueError(f"{key} is not a whole number in record {r.get('request_id', '?')}")
    if n < 0:
        raise ValueError(f"negative token count in record {r.get('request_id', '?')}")
    return int(n)


def is_cache_hit(r: dict[str, Any]) -> bool:
    return str(r.get("cache_hit") or "").strip().lower() in ("true", "1")


def from_litellm(r: dict[str, Any]) -> Usage:
    """One LiteLLM spend log record as a usage record.

        team: the team alias in the metadata, else the team id, else "unassigned".
        app: the first request tag, else "unknown". provider: `custom_llm_provider`, else the prefix of `model`
        ("azure/gpt-x" gives "azure" and "gpt-x"; the prefix is kept when it names another provider, as with
    "together_ai" and "meta-llama/..."). Cached input tokens are not read yet: counted as 0.
    """
    meta = _as_obj(r.get("metadata")) or {}
    if not isinstance(meta, dict):
        meta = {}
    tags = _as_obj(r.get("request_tags")) or []
    if not isinstance(tags, list):
        tags = [tags]
    model = _first(r.get("model"), r.get("model_group"))
    provider = _first(r.get("custom_llm_provider"))
    if "/" in model:
        prefix, rest = model.split("/", 1)
        if not provider or provider == prefix:
            provider, model = prefix, rest
    timestamp = _first(r.get("startTime"), r.get("start_time"), r.get("timestamp"))
    if not timestamp:
        raise ValueError(f"no startTime in record {r.get('request_id', '?')}")
    if "prompt_tokens" not in r and "completion_tokens" not in r:
        raise ValueError("no per-request tokens: export the spend logs with summarize=false or from /spend/logs/v2")
    return Usage(
        timestamp=timestamp,
        user=_first(r.get("user"), meta.get("user_api_key_user_id"), r.get("end_user")) or UNKNOWN,
        team=_first(meta.get("user_api_key_team_alias"), r.get("team_id"), meta.get("user_api_key_team_id")) or UNASSIGNED_TEAM,
        app=_first(tags[0] if tags else "") or UNKNOWN,
        provider=provider or UNKNOWN,
        model=model,
        input_tokens=_tokens(r, "prompt_tokens"),
        output_tokens=_tokens(r, "completion_tokens"),
        cached_input_tokens=0,
    )


def load_litellm(path: Path) -> list[Usage]:
    """A LiteLLM spend logs export: a JSON array, the paginated wrapper, or JSON Lines. Cache hits are skipped."""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"{path} is empty")
    try:
        data: Any = json.loads(text)
    except json.JSONDecodeError:
        data = []
        for i, line in enumerate(text.splitlines(), 1):
            if line.strip():
                try:
                    data.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise ValueError(f"{path}, line {i}: not valid JSON ({e.msg})") from None
    if isinstance(data, dict):
        data = data.get("data", [data])
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise ValueError(f"{path}: expected a list of spend log records")
    return [from_litellm(r) for r in data if not is_cache_hit(r)]
