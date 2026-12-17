"""Bounded result serialization checks (FR-005, SEC-006, SEC-007)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import pytest
from pydantic import SecretStr

from databridge.config import Settings
from databridge.execution.executor import build_paged_statement
from databridge.execution.results import (
    Column,
    ResponseBudgetError,
    ResultPage,
    _serialize_value,
    build_result_page,
)
from databridge.security.policy import SecurityPolicy
from databridge.security.rules import ValidatedQuery
from databridge.security.validator import validate

pytestmark = pytest.mark.unit


def _result(**overrides: object) -> ResultPage:
    """Build one result page under explicit limits (FR-005)."""
    arguments: dict[str, object] = {
        "columns": [Column("n", "int4")],
        "raw_rows": [(1,), (2,), (3,)],
        "page": 1,
        "page_size": 2,
        "requested_page_size": 2,
        "max_page_size": 2,
        "max_response_bytes": 10000,
        "duration_ms": 8,
    }
    arguments.update(overrides)
    return build_result_page(**cast(dict[str, Any], arguments))


def test_FR_005_result_serializes_postgres_types_as_json_values() -> None:
    """Numbers, temporal values, UUIDs, bytes, JSON, and arrays have stable encodings."""
    values = (
        Decimal("12.340"),
        datetime(2026, 12, 15, tzinfo=UTC),
        date(2026, 12, 15),
        UUID("12345678-1234-5678-1234-567812345678"),
        b"abc",
        {"amount": Decimal("2.5")},
        [Decimal("1.2"), date(2026, 1, 1)],
    )

    encoded = [_serialize_value(value)[0] for value in values]

    assert encoded == [
        "12.340",
        "2026-12-15T00:00:00+00:00",
        "2026-12-15",
        "12345678-1234-5678-1234-567812345678",
        "<bytes: 3>",
        {"amount": "2.5"},
        ["1.2", "2026-01-01"],
    ]
    json.dumps(encoded)


def test_SEC_006_page_fetch_and_clamp_metadata() -> None:
    """Only page_size rows are output and the extra fetched row reports has_more."""
    result = _result(requested_page_size=50, max_page_size=2)

    assert result.rows == [[1], [2]]
    assert result.row_count == 2
    assert result.has_more is True
    assert result.page_size_clamped is True
    assert result.truncated is False


def test_SEC_007_response_size_drops_trailing_rows_with_explicit_reason() -> None:
    """Rows are removed until compact serialized JSON fits the configured byte cap."""
    result = _result(
        columns=[Column("wide", "text")],
        raw_rows=[("x" * 500,), ("y" * 500,)],
        page_size=2,
        requested_page_size=2,
        max_page_size=2,
        max_response_bytes=400,
    )

    assert len(json.dumps(result.as_dict(), separators=(",", ":")).encode()) <= 400
    assert result.truncated is True
    assert result.truncation_reason == "response_size"
    assert result.rows == []
    assert result.has_more is True


def test_SEC_007_long_cells_include_marker_and_original_length() -> None:
    """Text and JSON cells are explicitly marked when their content is truncated."""
    text_value, text_truncated = _serialize_value("x" * 5000)
    json_value, json_truncated = _serialize_value({"payload": "x" * 5000})

    assert text_truncated is True
    assert "truncated; original length=5000" in text_value
    assert json_truncated is True
    assert json_value["_truncated"] is True
    assert json_value["original_length"] > 5000


def test_SEC_007_metadata_alone_over_budget_is_an_explicit_error() -> None:
    """The builder fails explicitly if columns and notes alone cannot fit the cap."""
    with pytest.raises(ResponseBudgetError):
        _result(columns=[Column("n" * 5000, "text")], raw_rows=[], max_response_bytes=1000)


def test_AD_005_page_wrapper_uses_ast_sql_and_bind_parameters() -> None:
    """The wrapper is generated from normalized AST SQL, with no original comments."""
    policy = SecurityPolicy.from_settings(
        Settings(database_url=SecretStr("postgresql+psycopg://test:placeholder@localhost/db"))
    )
    validated = validate("SELECT id, id FROM public.customers ORDER BY id -- comment", policy)
    assert isinstance(validated, ValidatedQuery)

    statement = build_paged_statement(validated)

    assert "-- comment" not in statement
    assert statement.startswith("SELECT * FROM (SELECT id, id FROM public.customers ORDER BY id")
    assert statement.endswith(
        "AS _databridge_page LIMIT :_databridge_limit OFFSET :_databridge_offset"
    )
    assert ":_databridge_limit" in statement
    assert ":_databridge_offset" in statement
