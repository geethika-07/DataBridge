"""Executor SQL construction and bounded fetching (SEC-004/005/006, AD-005)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import SecretStr
from sqlglot import exp, parse_one

from databridge.config import Settings
from databridge.database.engine import create_engine
from databridge.execution.executor import (
    _column_type,
    _fetch_bounded,
    _search_path_statement,
    build_paged_statement,
)
from databridge.security.policy import SecurityPolicy
from databridge.security.rules import ValidatedQuery
from databridge.security.validator import validate

pytestmark = pytest.mark.unit


def _settings(**overrides: object) -> Settings:
    """Build settings with no external connection (FR-009)."""
    return Settings(
        database_url=SecretStr("postgresql+psycopg://test:placeholder@localhost/db"),
        **overrides,
    )


def test_SEC_006_fetch_bounded_uses_only_page_plus_one_rows() -> None:
    """The SQLAlchemy result must provide fetchmany; fetchall is not used (SEC-006)."""

    class Result:
        returns_rows = True
        cursor = SimpleNamespace(description=[("id", 23), ("id", 25)])

        def __init__(self) -> None:
            self.fetch_limit: int | None = None
            self.closed = False

        def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
            self.fetch_limit = size
            return [(1, "a"), (2, "b"), (3, "c")][:size]

        def close(self) -> None:
            self.closed = True

    result = Result()

    class SyncConnection:
        def execution_options(self, **_options: object) -> SyncConnection:
            return self

        def execute(self, _statement: object, _parameters: object) -> Result:
            return result

    columns, rows = _fetch_bounded(
        SyncConnection(),  # type: ignore[arg-type]
        "SELECT 1",
        {},
        3,
    )

    assert [column.name for column in columns] == ["id", "id"]
    assert [column.type for column in columns] == ["int4", "text"]
    assert len(rows) == 3
    assert result.fetch_limit == 3
    assert result.closed is True


def test_SEC_015_search_path_uses_dialect_quoted_schema_names() -> None:
    """Configured identifiers are quoted rather than interpolated as SQL syntax (SEC-015)."""
    settings = _settings(allowed_schemas=["public", 'sales"; SET ROLE databridge_admin; --'])
    engine = create_engine(settings)
    try:
        statement = _search_path_statement(engine, settings)
        assert statement.startswith('SET LOCAL search_path TO public, "sales"";')
        assert "SET ROLE databridge_admin" in statement
    finally:
        engine.sync_engine.dispose()


def test_FR_005_unknown_expression_is_not_rewritten_from_raw_sql() -> None:
    """Non-query trees used in validator-bypass tests are regenerated from their AST."""
    expression = cast(exp.Expression, parse_one("DROP TABLE customers", read="postgres"))
    query = ValidatedQuery(sql="SELECT 1", expression=expression)

    assert build_paged_statement(query) == "DROP TABLE customers"


def test_FR_005_page_statement_preserves_ordered_select_ast() -> None:
    """A page wrapper surrounds the normalized statement and leaves its ordering intact."""
    result = validate(
        "SELECT id FROM public.customers ORDER BY id",
        SecurityPolicy.from_settings(_settings()),
    )
    assert isinstance(result, ValidatedQuery)

    assert "ORDER BY id" in build_paged_statement(result)


def test_FR_005_postgres_type_oid_labels_are_stable() -> None:
    """The installed psycopg type registry supplies labels for PostgreSQL OIDs."""
    assert _column_type(1700) == "numeric"
    assert _column_type(2950) == "uuid"
    assert _column_type(1007) == "int4[]"
    assert _column_type("invalid") == "unknown"
