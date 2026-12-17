"""SQLSTATE normalization and secret-safe errors (FR-006, NFR-009)."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import OperationalError

from databridge.execution.errors import category_for_sqlstate, map_database_error
from databridge.schemas.errors import ErrorCategory

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("sqlstate", "category"),
    [
        ("42601", ErrorCategory.SYNTAX_ERROR),
        ("42P01", ErrorCategory.UNDEFINED_OBJECT),
        ("42703", ErrorCategory.UNDEFINED_OBJECT),
        ("42883", ErrorCategory.UNDEFINED_OBJECT),
        ("3F000", ErrorCategory.UNDEFINED_OBJECT),
        ("42501", ErrorCategory.PERMISSION_DENIED),
        ("25006", ErrorCategory.PERMISSION_DENIED),
        ("57014", ErrorCategory.TIMEOUT),
        ("55P03", ErrorCategory.TIMEOUT),
        ("22012", ErrorCategory.DATA_ERROR),
        ("42804", ErrorCategory.DATA_ERROR),
        ("42846", ErrorCategory.DATA_ERROR),
        ("08006", ErrorCategory.DATABASE_UNAVAILABLE),
        ("53100", ErrorCategory.DATABASE_UNAVAILABLE),
        ("57P01", ErrorCategory.DATABASE_UNAVAILABLE),
        ("XX000", ErrorCategory.INTERNAL_ERROR),
        (None, ErrorCategory.INTERNAL_ERROR),
    ],
)
def test_FR_006_sqlstate_maps_to_spec_category(
    sqlstate: str | None,
    category: ErrorCategory,
) -> None:
    """SQLSTATE classes map exactly to mcp-tools-spec section 7 (FR-006)."""
    assert category_for_sqlstate(sqlstate) is category


def test_NFR_009_internal_errors_hide_driver_text_and_include_correlation_id() -> None:
    """Unexpected driver details are not serialized to clients (NFR-009)."""
    error = RuntimeError("secret host path C:\\private\\driver stack trace")

    envelope = map_database_error(error)
    body = envelope.model_dump(mode="json")

    assert body["error"]["category"] == "INTERNAL_ERROR"
    assert body["error"]["correlation_id"]
    assert "C:\\private" not in str(body)
    assert "driver stack trace" not in str(body)


def test_FR_006_read_only_sqlstate_has_specific_public_message() -> None:
    """PostgreSQL 25006 identifies the read-only transaction protection (SEC-004)."""

    class DriverFailure(Exception):
        sqlstate = "25006"

    envelope = map_database_error(DriverFailure("private driver text"))

    assert envelope.error.category is ErrorCategory.PERMISSION_DENIED
    assert envelope.error.sqlstate == "25006"
    assert "transaction is read only" in envelope.error.message
    assert "private driver text" not in envelope.error.message


def test_FR_006_connection_operational_error_is_unavailable_without_sqlstate() -> None:
    """Connection failures without a PostgreSQL SQLSTATE map to DATABASE_UNAVAILABLE."""
    error = OperationalError("SELECT 1", {}, RuntimeError("private connect detail"))

    envelope = map_database_error(error)

    assert envelope.error.category is ErrorCategory.DATABASE_UNAVAILABLE
    assert envelope.error.sqlstate is None
    assert "private connect detail" not in envelope.error.message
