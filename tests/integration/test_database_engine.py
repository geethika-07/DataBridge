"""PostgreSQL engine and role-policy integration tests (SEC-003, SEC-004)."""

from __future__ import annotations

import asyncio

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from databridge.config import Settings
from databridge.database.engine import StartupCheckError, create_engine, verify_role_safety
from databridge.database.event_loop import configure_event_loop_policy

pytestmark = pytest.mark.integration


def _make_engine(url: SecretStr) -> AsyncEngine:
    """Create an engine from a test URL without disclosing it in output."""
    return create_engine(Settings(database_url=url))


def test_AD_007_async_psycopg_connection_and_select_one(test_database_url: SecretStr) -> None:
    """Open a real async psycopg connection using the configured Windows policy."""
    configure_event_loop_policy()
    engine = _make_engine(test_database_url)

    async def check_connection() -> int:
        async with engine.connect() as connection:
            result = await connection.execute(text("SELECT 1"))
            return int(result.scalar_one())

    try:
        assert asyncio.run(check_connection()) == 1
    finally:
        asyncio.run(engine.dispose())


def test_SEC_003_read_only_role_passes_startup_check(test_database_url: SecretStr) -> None:
    """The least-privilege test role passes the full startup policy check."""
    configure_event_loop_policy()
    engine = _make_engine(test_database_url)

    async def check_role() -> None:
        async with engine.connect() as connection:
            await verify_role_safety(connection, ["public"])

    try:
        asyncio.run(check_role())
    finally:
        asyncio.run(engine.dispose())


def test_SEC_003_admin_role_fails_startup_check(test_admin_database_url: SecretStr) -> None:
    """The privileged admin role is refused by the startup safety check."""
    configure_event_loop_policy()
    engine = _make_engine(test_admin_database_url)

    async def check_role() -> None:
        async with engine.connect() as connection:
            with pytest.raises(StartupCheckError):
                await verify_role_safety(connection, ["public"])

    try:
        asyncio.run(check_role())
    finally:
        asyncio.run(engine.dispose())


def test_SEC_003_SEC_004_write_as_read_only_role_is_rejected(
    test_database_url: SecretStr,
) -> None:
    """A write attempted under the read-only role fails with a PostgreSQL SQLSTATE."""
    configure_event_loop_policy()
    engine = _make_engine(test_database_url)

    async def check_write() -> None:
        async with engine.connect() as connection:
            await connection.execute(text("SET TRANSACTION READ ONLY"))
            username = await connection.scalar(text("SELECT current_user"))
            assert username == "databridge_ro"
            with pytest.raises(DBAPIError) as error:
                await connection.execute(
                    text(
                        "INSERT INTO customers (id, name, email, registered_at, status) "
                        "VALUES (0, 'T1.3 permission probe', 't13-probe@example.invalid', "
                        "now(), 'active')"
                    )
                )
            assert getattr(error.value.orig, "sqlstate", None) in {"42501", "25006"}
            await connection.rollback()

    try:
        asyncio.run(check_write())
    finally:
        asyncio.run(engine.dispose())
