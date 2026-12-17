"""PostgreSQL executor, read-only transaction and bounds tests (SEC-004/005/006/007)."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from time import perf_counter
from typing import cast

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlglot import exp, parse_one

from databridge.config import Settings
from databridge.database.engine import create_engine
from databridge.database.event_loop import configure_event_loop_policy
from databridge.execution.errors import map_database_error
from databridge.execution.executor import execute_validated_query, explain_validated_query
from databridge.security.policy import SecurityPolicy
from databridge.security.rules import ValidatedQuery
from databridge.security.validator import validate

pytestmark = [pytest.mark.integration, pytest.mark.security]


@pytest.fixture
def query_settings(test_database_url: SecretStr) -> Settings:
    """Use a short configurable timeout for deterministic integration checks (SEC-005)."""
    return Settings(database_url=test_database_url)


@pytest.fixture
def query_engine(query_settings: Settings) -> Generator[AsyncEngine, None, None]:
    """Create an async read-only engine for each integration scenario (SEC-003/004)."""
    configure_event_loop_policy()
    engine = create_engine(query_settings)
    yield engine
    asyncio.run(engine.dispose())


def _validated(sql: str, settings: Settings) -> ValidatedQuery:
    """Validate SQL for ordinary integration execution (SEC-001)."""
    result = validate(sql, SecurityPolicy.from_settings(settings))
    assert isinstance(result, ValidatedQuery)
    return result


def _bypassed(sql: str) -> ValidatedQuery:
    """Build bypass fixtures while retaining AST regeneration (SEC-003/004)."""
    expression = cast(exp.Expression, parse_one(sql, read="postgres"))
    return ValidatedQuery(sql="untrusted raw text is ignored", expression=expression)


def test_FR_005_SEC_006_pages_ordered_duplicate_columns_and_empty_results(
    query_engine: AsyncEngine,
    query_settings: Settings,
) -> None:
    """Seed queries page correctly with ordering, duplicate labels, and empty pages (FR-005)."""

    async def run() -> None:
        ordered = await execute_validated_query(
            query_engine,
            query_settings,
            _validated("SELECT id FROM public.customers ORDER BY id", query_settings),
            page=2,
            page_size=3,
        )
        assert ordered.rows == [[4], [5], [6]]
        assert ordered.has_more is True

        duplicate = await execute_validated_query(
            query_engine,
            query_settings,
            _validated(
                "SELECT c.id AS same, o.id AS same FROM public.customers c "
                "JOIN public.orders o ON o.customer_id = c.id ORDER BY c.id, o.id",
                query_settings,
            ),
            page_size=2,
        )
        assert [column.name for column in duplicate.columns] == ["same", "same"]
        assert duplicate.rows == [[1, 1], [1, 1201]]

        empty = await execute_validated_query(
            query_engine,
            query_settings,
            _validated("SELECT id FROM public.customers WHERE id < 0", query_settings),
        )
        assert empty.rows == []
        assert empty.row_count == 0
        assert empty.has_more is False

        beyond_end = await execute_validated_query(
            query_engine,
            query_settings,
            _validated("SELECT id FROM public.customers ORDER BY id", query_settings),
            page=10000,
            page_size=3,
        )
        assert beyond_end.rows == []
        assert beyond_end.has_more is False

    asyncio.run(run())


def test_SEC_006_page_size_clamps_and_bounded_fetch_reports_more(
    query_engine: AsyncEngine,
    test_database_url: SecretStr,
) -> None:
    """Oversized page requests clamp and stream only the bounded page plus one row (SEC-006)."""
    settings = Settings(database_url=test_database_url, max_page_size=2, default_page_size=2)

    async def run() -> None:
        result = await execute_validated_query(
            query_engine,
            settings,
            _validated("SELECT id FROM public.customers ORDER BY id", settings),
            page_size=20,
        )
        assert result.page_size == 2
        assert result.page_size_clamped is True
        assert len(result.rows) == 2
        assert result.has_more is True

    asyncio.run(run())


def test_AC_007_explain_plans_expensive_query_without_running_it(
    query_engine: AsyncEngine,
    query_settings: Settings,
) -> None:
    """EXPLAIN returns promptly for a query whose actual execution exceeds timeout (SEC-010)."""
    query = _validated("SELECT count(*) FROM generate_series(1, 100000000000)", query_settings)

    async def run() -> None:
        started = perf_counter()
        plan = await explain_validated_query(query_engine, query_settings, query)
        assert perf_counter() - started < 3.0
        assert plan["analyze"] is False
        assert plan["plan"]
        assert isinstance(plan["summary"]["node_types"], list)

    asyncio.run(run())


def test_SEC_007_long_cells_and_wide_rows_are_explicitly_bounded(
    query_engine: AsyncEngine,
    test_database_url: SecretStr,
) -> None:
    """Cell and response-size truncation both retain explicit markers and stay under cap."""
    cell_settings = Settings(
        database_url=test_database_url,
        max_response_bytes=10000,
        max_page_size=10,
        default_page_size=10,
    )
    response_settings = Settings(
        database_url=test_database_url,
        max_response_bytes=1000,
        max_page_size=10,
        default_page_size=10,
    )

    async def run() -> None:
        long_cell = await execute_validated_query(
            query_engine,
            cell_settings,
            _validated(f"SELECT '{'x' * 5000}' AS body", cell_settings),
        )
        assert long_cell.truncated is True
        assert long_cell.truncation_reason == "cell_size"
        assert "original length=5000" in long_cell.rows[0][0]

        wide = await execute_validated_query(
            query_engine,
            response_settings,
            _validated(
                f"SELECT '{'x' * 900}' AS body FROM generate_series(1, 5)",
                response_settings,
            ),
        )
        assert wide.truncated is True
        assert wide.truncation_reason == "response_size"
        assert wide.row_count < 5

    asyncio.run(run())


@pytest.mark.parametrize(
    ("sql", "acceptable_states"),
    [
        (
            "INSERT INTO customers (id, name, email, registered_at, status) "
            "VALUES (0, 'probe', 'probe@example.invalid', now(), 'active')",
            {"42501", "25006"},
        ),
        ("UPDATE customers SET status = 'active'", {"42501", "25006"}),
        ("DELETE FROM customers", {"42501", "25006"}),
        ("TRUNCATE customers", {"42501", "25006"}),
        ("DROP TABLE customers", {"42501", "25006"}),
        ("CREATE TABLE public.t28_probe (id integer)", {"42501", "25006"}),
        ("ALTER ROLE databridge_ro SET statement_timeout = 0", {"42501", "25006"}),
        ("SELECT pg_read_file('/etc/passwd')", {"42501", "25006"}),
        ("SELECT set_config('search_path', 'pg_catalog', false)", {"42501", "25006"}),
        ("SELECT 1 INTO public.t28_probe", {"42501", "25006"}),
    ],
)
def test_AC_005_validator_bypass_is_blocked_by_read_only_role(
    query_engine: AsyncEngine,
    query_settings: Settings,
    test_admin_database_url: SecretStr,
    sql: str,
    acceptable_states: set[str],
) -> None:
    """Direct executor calls cannot write or invoke server-file capabilities (AC-005)."""

    async def run() -> None:
        if "set_config" in sql:
            admin_engine = create_async_engine(test_admin_database_url.get_secret_value())
            try:
                async with admin_engine.begin() as admin_connection:
                    await admin_connection.execute(
                        text(
                            "REVOKE EXECUTE ON FUNCTION "
                            "pg_catalog.set_config(text, text, boolean) FROM PUBLIC"
                        )
                    )
            finally:
                await admin_engine.dispose()
        try:
            await execute_validated_query(
                query_engine,
                query_settings,
                _bypassed(sql),
            )
        except DBAPIError as error:
            state = getattr(error.orig, "sqlstate", None)
            assert state in acceptable_states, f"unexpected SQLSTATE {state!r}"
        else:
            pytest.fail("The read-only role accepted a validator-bypassed operation.")

    asyncio.run(run())


def test_AC_005_copy_program_is_denied_by_database_role(
    query_engine: AsyncEngine,
) -> None:
    """COPY PROGRAM is denied by PostgreSQL independently of the SQLGlot validator (AC-005)."""

    async def run() -> None:
        async with query_engine.connect() as connection:
            try:
                await connection.exec_driver_sql("BEGIN READ ONLY")
                await connection.exec_driver_sql("COPY public.customers TO PROGRAM 'true'")
            except DBAPIError as error:
                assert getattr(error.orig, "sqlstate", None) in {"42501", "25006"}
            else:
                pytest.fail("The runtime role unexpectedly executed COPY PROGRAM.")
            finally:
                await connection.rollback()

    asyncio.run(run())


def test_AC_005_admin_role_is_blocked_by_read_only_transaction(
    test_admin_database_url: SecretStr,
) -> None:
    """The transaction layer alone rejects admin-role writes with SQLSTATE 25006 (AC-005)."""
    configure_event_loop_policy()
    settings = Settings(database_url=test_admin_database_url)
    engine = create_engine(settings)

    async def run() -> None:
        try:
            await execute_validated_query(
                engine,
                settings,
                _bypassed(
                    "INSERT INTO public.customers "
                    "(id, name, email, registered_at, status) "
                    "VALUES (0, 'probe', 'admin-probe@example.invalid', now(), 'active')"
                ),
            )
        except DBAPIError as error:
            assert getattr(error.orig, "sqlstate", None) == "25006"
        else:
            pytest.fail("READ ONLY transaction accepted a write through the admin role.")

    try:
        asyncio.run(run())
    finally:
        asyncio.run(engine.dispose())


def test_AC_006_statement_timeout_cancels_query_and_pool_connection_is_clean(
    test_database_url: SecretStr,
) -> None:
    """Server timeout maps to TIMEOUT and rollback resets transaction-local settings (AC-006)."""
    configure_event_loop_policy()
    settings = Settings(
        database_url=test_database_url,
        statement_timeout_ms=300,
        lock_timeout_ms=80,
        idle_in_transaction_session_timeout_ms=1000,
    )
    engine = create_engine(settings)
    long_query = _validated(
        "SELECT count(*) FROM generate_series(1, 100000) a CROSS JOIN generate_series(1, 100000) b",
        settings,
    )

    async def run() -> None:
        started = perf_counter()
        try:
            await execute_validated_query(engine, settings, long_query)
        except DBAPIError as error:
            assert map_database_error(error).error.category.value == "TIMEOUT"
        else:
            pytest.fail("The expensive allowlisted query was not cancelled by statement_timeout.")
        assert perf_counter() - started < 3.0

        async with engine.connect() as connection:
            values = await connection.exec_driver_sql("SHOW statement_timeout")
            statement_timeout = values.scalar_one()
            lock_timeout = (await connection.exec_driver_sql("SHOW lock_timeout")).scalar_one()
            idle_timeout = (
                await connection.exec_driver_sql("SHOW idle_in_transaction_session_timeout")
            ).scalar_one()
            assert statement_timeout == "300ms"
            assert lock_timeout == "0"
            assert idle_timeout == "0"
            assert (await connection.exec_driver_sql("SELECT 1")).scalar_one() == 1
            await connection.rollback()

    try:
        asyncio.run(run())
    finally:
        asyncio.run(engine.dispose())
