"""Database engine unit tests for SEC-003, SEC-004, and SEC-005."""

from __future__ import annotations

import asyncio
from typing import Any, cast

import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import SecretStr

from databridge.config import Settings
from databridge.database.engine import (
    StartupCheckError,
    build_libpq_options,
    create_engine,
    verify_role_safety,
)
from databridge.database.event_loop import configure_event_loop_policy

pytestmark = pytest.mark.unit


def make_settings() -> Settings:
    """Build settings for isolated engine tests without a real database."""
    return Settings(
        database_url=SecretStr("postgresql+psycopg://test_user:test_pass@localhost/test_db")
    )


def test_SEC_004_SEC_005_libpq_options_are_valid_and_complete() -> None:
    """Psycopg parses the read-only, timeout, and application-name option string."""
    settings = make_settings()
    options = build_libpq_options(settings)

    parsed = conninfo_to_dict(make_conninfo("", options=options))

    assert parsed["options"] == (
        "-c default_transaction_read_only=on -c statement_timeout=5000 "
        "-c application_name=databridge"
    )


def test_SEC_003_engine_uses_expected_async_pool_options() -> None:
    """The engine is async and applies bounded, health-checked pool settings."""
    engine = create_engine(make_settings())
    try:
        assert engine.dialect.is_async
        pool = cast(Any, engine.pool)
        assert pool.size() == 5
        assert pool._max_overflow == 2
        assert pool._timeout == 5
        assert pool._recycle == 1800
        assert pool._pre_ping is True
    finally:
        asyncio.run(engine.dispose())


class FakeResult:
    """Minimal result adapter for the role-check unit test."""

    def __init__(self, row: dict[str, object]) -> None:
        self.row = row

    def mappings(self) -> FakeResult:
        return self

    def one_or_none(self) -> dict[str, object]:
        return self.row


class FakeConnection:
    """Capture fixed SQL and return an unsafe role status without a database."""

    def __init__(self) -> None:
        self.statement = ""
        self.parameters: dict[str, object] = {}

    async def execute(self, statement: Any, parameters: dict[str, object]) -> FakeResult:
        self.statement = str(statement)
        self.parameters = parameters
        return FakeResult(
            {
                "is_superuser": True,
                "can_create_roles": False,
                "can_create_databases": False,
                "can_bypass_rls": False,
                "read_only": True,
                "can_create_schema": False,
                "can_write_tables": False,
                "member_read_files": False,
                "member_write_files": False,
                "member_execute_program": False,
                "member_monitor": False,
                "has_role_membership": False,
            }
        )


def test_SEC_003_role_check_uses_bound_schemas_and_static_error() -> None:
    """Role checks bind allowed schemas and return static failure text."""
    fake_connection = FakeConnection()

    with pytest.raises(StartupCheckError) as error:
        asyncio.run(
            verify_role_safety(
                fake_connection,  # type: ignore[arg-type]
                ["public", "sales"],
            )
        )

    assert str(error.value) == "Connected role must not be a superuser."
    assert "public" not in str(error.value)
    assert "sales" not in str(error.value)
    assert ":allowed_schemas" in fake_connection.statement
    assert fake_connection.parameters == {"allowed_schemas": ["public", "sales"]}


def test_AD_007_windows_event_policy_selects_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Windows helper selects the selector policy before loop creation."""
    import asyncio as asyncio_module
    import sys as sys_module

    class FakeSelectorPolicy:
        """Marker policy class for this test."""

    policies: list[object] = []
    monkeypatch.setattr(sys_module, "platform", "win32")
    monkeypatch.setattr(
        asyncio_module,
        "WindowsSelectorEventLoopPolicy",
        FakeSelectorPolicy,
        raising=False,
    )
    monkeypatch.setattr(asyncio_module, "set_event_loop_policy", policies.append)

    configure_event_loop_policy()

    assert len(policies) == 1
    assert isinstance(policies[0], FakeSelectorPolicy)


def test_AD_007_event_policy_is_noop_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-Windows platforms retain their native asyncio policy."""
    import asyncio as asyncio_module
    import sys as sys_module

    policies: list[object] = []
    monkeypatch.setattr(sys_module, "platform", "linux")
    monkeypatch.setattr(asyncio_module, "set_event_loop_policy", policies.append)

    configure_event_loop_policy()

    assert policies == []
