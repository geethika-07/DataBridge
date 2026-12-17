"""Bounded PostgreSQL result serialization for FR-005, SEC-006 and SEC-007."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID

_MAX_CELL_CHARS = 4096
_NOTES = ["Pagination uses offsets; add ORDER BY for stable pages."]


@dataclass(frozen=True, slots=True)
class Column:
    """One returned column with its PostgreSQL type label (FR-005)."""

    name: str
    type: str

    def as_dict(self) -> dict[str, str]:
        """Serialize the public column shape (FR-005)."""
        return {"name": self.name, "type": self.type}


@dataclass(slots=True)
class ResultPage:
    """Structured and byte-bounded query output (FR-004, FR-005, SEC-006/007)."""

    columns: list[Column]
    rows: list[list[Any]]
    row_count: int
    page: int
    page_size: int
    page_size_clamped: bool
    has_more: bool
    truncated: bool
    truncation_reason: str | None
    duration_ms: int
    notes: list[str]

    def as_dict(self) -> dict[str, Any]:
        """Return JSON-native output matching mcp-tools-spec section 5."""
        return {
            "ok": True,
            "columns": [column.as_dict() for column in self.columns],
            "rows": self.rows,
            "row_count": self.row_count,
            "page": self.page,
            "page_size": self.page_size,
            "page_size_clamped": self.page_size_clamped,
            "has_more": self.has_more,
            "truncated": self.truncated,
            "truncation_reason": self.truncation_reason,
            "duration_ms": self.duration_ms,
            "notes": self.notes,
        }


class ResponseBudgetError(ValueError):
    """Raised when response metadata alone cannot fit the configured response cap."""


def _json_size(value: Any) -> int:
    """Measure compact UTF-8 JSON bytes with strict JSON number handling (SEC-007)."""

    def default(item: Any) -> str:
        if isinstance(item, Decimal):
            return str(item)
        if isinstance(item, (datetime, date, time)):
            return item.isoformat()
        if isinstance(item, UUID):
            return str(item)
        if isinstance(item, (bytes, bytearray, memoryview)):
            return f"<bytes: {len(item)}>"
        raise TypeError(f"Unsupported JSON value: {type(item).__name__}")

    return len(
        json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
            default=default,
        ).encode()
    )


def _cell_marker(value: str, original_length: int, limit: int) -> str:
    """Truncate one text value while preserving an explicit original-length marker."""
    marker = f"…<truncated; original length={original_length}>"
    return value[: max(0, limit - len(marker))] + marker


def _serialize_value(value: Any, limit: int = _MAX_CELL_CHARS) -> tuple[Any, bool]:
    """Convert driver values into JSON-safe values and explicitly truncate long cells."""
    if value is None or isinstance(value, (bool, int)):
        return value, False
    if isinstance(value, Decimal):
        return str(value), False
    if isinstance(value, float):
        return (value, False) if math.isfinite(value) else (str(value), False)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat(), False
    if isinstance(value, UUID):
        return str(value), False
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<bytes: {len(value)}>", False
    if isinstance(value, str):
        if len(value) <= limit:
            return value, False
        return _cell_marker(value, len(value), limit), True
    if isinstance(value, dict):
        original_length = _json_size(value)
        serialized: dict[str, Any] = {}
        truncated = False
        for key, item in value.items():
            encoded, item_truncated = _serialize_value(item, limit)
            serialized[str(key)] = encoded
            truncated = truncated or item_truncated
        if _json_size(serialized) <= limit:
            return serialized, truncated
        encoded = json.dumps(serialized, ensure_ascii=False, separators=(",", ":"))
        preview = _cell_marker(encoded, len(encoded), limit)
        return {
            "_truncated": True,
            "original_length": original_length,
            "preview": preview,
        }, True
    if isinstance(value, (list, tuple)):
        original_length = _json_size(value)
        serialized_list: list[Any] = []
        truncated = False
        for item in value:
            encoded, item_truncated = _serialize_value(item, limit)
            serialized_list.append(encoded)
            truncated = truncated or item_truncated
        if _json_size(serialized_list) <= limit:
            return serialized_list, truncated
        encoded = json.dumps(serialized_list, ensure_ascii=False, separators=(",", ":"))
        marker = {"_truncated": True, "original_length": original_length}
        return [marker], True
    return str(value), False


def build_result_page(
    *,
    columns: list[Column],
    raw_rows: list[tuple[Any, ...]],
    page: int,
    page_size: int,
    requested_page_size: int,
    max_page_size: int,
    max_response_bytes: int,
    duration_ms: int,
) -> ResultPage:
    """Serialize at most one fetched page, reporting cell and response truncation (FR-005)."""
    clamped = requested_page_size > max_page_size
    rows_to_encode = raw_rows[:page_size]
    has_more = len(raw_rows) > page_size
    encoded_rows: list[list[Any]] = []
    cell_truncated = False
    for row in rows_to_encode:
        values: list[Any] = []
        for value in row:
            serialized, truncated = _serialize_value(value)
            values.append(serialized)
            cell_truncated = cell_truncated or truncated
        encoded_rows.append(values)

    result = ResultPage(
        columns=columns,
        rows=encoded_rows,
        row_count=len(encoded_rows),
        page=page,
        page_size=page_size,
        page_size_clamped=clamped,
        has_more=has_more,
        truncated=cell_truncated,
        truncation_reason="cell_size" if cell_truncated else None,
        duration_ms=duration_ms,
        notes=list(_NOTES),
    )
    if cell_truncated:
        result.notes.append("Some cell values were truncated with original-length markers.")
    while _json_size(result.as_dict()) > max_response_bytes and result.rows:
        result.rows.pop()
        result.row_count = len(result.rows)
        result.has_more = True
        result.truncated = True
        result.truncation_reason = "response_size"
    if _json_size(result.as_dict()) > max_response_bytes:
        raise ResponseBudgetError("Query result metadata exceeds the configured response limit.")
    return result
