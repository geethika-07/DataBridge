"""Append-only JSON-lines audit records for query attempts (FR-008, SEC-013)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4

_LOCK = Lock()
_QUOTED = re.compile(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"")


def _safe_query(query: str) -> str:
    """Mask quoted SQL values so literal credentials never enter the audit file."""
    return _QUOTED.sub("'[REDACTED]'", query)


def write_query_audit(
    path: Path,
    *,
    tool: str,
    query: str,
    status: str,
    duration_ms: int,
    row_count: int | None = None,
    category: str | None = None,
    rule_id: str | None = None,
    correlation_id: str | None = None,
) -> None:
    """Append one secret-masked query attempt as a single JSON line (FR-008, SEC-013)."""
    record: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "tool": tool,
        "query": _safe_query(query),
        "status": status,
        "category": category,
        "rule_id": rule_id,
        "duration_ms": max(0, duration_ms),
        "row_count": row_count,
        "correlation_id": correlation_id or str(uuid4()),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    with _LOCK, path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(encoded)
