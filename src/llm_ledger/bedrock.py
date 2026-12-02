"""Amazon Bedrock model invocation logs (CloudWatch Logs or S3), as JSON or JSON Lines.

Plain records, CloudWatch Logs events (the record as a JSON string in `message`) and the gzipped S3 files.
The traffic that calls Bedrock directly, without a gateway. Team, app and agent come from the request metadata the
caller sets (`requestMetadata.team`, `requestMetadata.app`, `requestMetadata.agent`); without it, the team is the IAM
role of the caller and the user its session name. Bedrock reports cache reads and writes apart from `inputTokenCount`: the ledger adds them to the
input, and prices them at the cached and cache-write rates of the price book.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ._common import read_json_documents, whole
from .ledger import Usage


def _role_and_session(arn: str) -> tuple[str, str]:
    # arn:aws:sts::123456789012:assumed-role/Role/session or arn:aws:iam::123456789012:user/name
    tail = arn.split(":", 5)[-1] if arn else ""
    parts = tail.split("/")
    if parts[0] == "assumed-role" and len(parts) >= 3:
        return parts[1], parts[2]
    if parts[0] == "user" and len(parts) >= 2:
        return "", parts[-1]
    return "", ""


def model_of(model_id: str) -> str:
    """The model or inference profile id: an ARN keeps its last segment
    (`arn:aws:bedrock:eu-west-3:123456789012:inference-profile/eu.anthropic.claude-x` gives `eu.anthropic.claude-x`)."""
    if model_id.startswith("arn:") and "/" in model_id:
        return model_id.rsplit("/", 1)[1]
    return model_id


def _unwrap(r: Any) -> Any:
    """A CloudWatch Logs export wraps each record in an event whose `message` is the record as a JSON string."""
    if isinstance(r, dict) and isinstance(r.get("message"), str) and "schemaType" not in r:
        try:
            return json.loads(r["message"])
        except json.JSONDecodeError:
            raise ValueError("a CloudWatch event message is not valid JSON") from None
    return r


def from_bedrock(r: dict[str, Any]) -> Usage:
    where = f"invocation {r.get('requestId', '?')}"
    if not r.get("timestamp"):
        raise ValueError(f"no timestamp in {where}")
    meta = r.get("requestMetadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    role, session = _role_and_session(str((r.get("identity") or {}).get("arn") or ""))
    i, o = r.get("input") or {}, r.get("output") or {}
    fresh = whole(i.get("inputTokenCount"), "inputTokenCount", where)
    cache_read = whole(i.get("cacheReadInputTokenCount"), "cacheReadInputTokenCount", where)
    cache_write = whole(i.get("cacheWriteInputTokenCount"), "cacheWriteInputTokenCount", where)
    return Usage(
        timestamp=str(r["timestamp"]),
        user=str(meta.get("user") or session or "unknown"),
        team=str(meta.get("team") or role or "unassigned"),
        app=str(meta.get("app") or meta.get("application") or "unknown"),
        agent=str(meta.get("agent") or "").strip() or "unknown",
        provider="bedrock",
        model=model_of(str(r.get("modelId") or "")),
        input_tokens=fresh + cache_read + cache_write,
        output_tokens=whole(o.get("outputTokenCount"), "outputTokenCount", where),
        cached_input_tokens=cache_read,
        cache_write_input_tokens=cache_write,
    )


def load_bedrock(path: Path) -> list[Usage]:
    out = []
    for doc in read_json_documents(path):
        records = doc if isinstance(doc, list) else (doc.get("events") if isinstance(doc.get("events"), list) else [doc])
        for r in map(_unwrap, records):
            if not isinstance(r, dict):
                raise ValueError(f"{path}: expected invocation log records")  # noqa: TRY004 (bad input data)
            if r.get("schemaType", "ModelInvocationLog") != "ModelInvocationLog":
                continue
            out.append(from_bedrock(r))
    return out
