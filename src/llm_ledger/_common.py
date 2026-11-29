"""Small helpers shared by the adapters."""

from __future__ import annotations

import gzip
import json
import math
from pathlib import Path
from typing import Any


def whole(value: Any, what: str, where: str) -> int:
    """A token count: a non-negative whole number, else a ValueError naming the record."""
    if value in (None, ""):
        return 0
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} is not a number in {where}") from None
    if not math.isfinite(n) or n != int(n):
        raise ValueError(f"{what} is not a whole number in {where}")
    if n < 0:
        raise ValueError(f"negative {what} in {where}")
    return int(n)


def read_json_documents(path: Path) -> list[Any]:
    """A JSON document, or JSON Lines (one document per line); gzip-compressed if the name ends in .gz."""
    raw = Path(path).read_bytes()
    if str(path).endswith(".gz"):
        try:
            raw = gzip.decompress(raw)
        except OSError:
            raise ValueError(f"{path}: not a valid gzip file") from None
    text = raw.decode("utf-8").strip()
    if not text:
        raise ValueError(f"{path} is empty")
    try:
        return [json.loads(text)]
    except json.JSONDecodeError:
        pass
    docs = []
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip():
            try:
                docs.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}, line {i}: not valid JSON ({e.msg})") from None
    return docs
