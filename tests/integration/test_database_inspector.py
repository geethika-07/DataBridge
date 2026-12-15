"""Seed database metadata integration tests (FR-001, FR-002, FR-003, FR-011)."""

from __future__ import annotations

import asyncio
from collections.abc import Generator

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from databridge.config import Settings
from databridge.database.engine import create_engine
from databridge.database.event_loop import configure_event_loop_policy
from databridge.database.inspector import describe_table, get_schema_context, list_tables
from databridge.schemas.errors import DataBridgeError, ErrorCategory

pytestmark = pytest.mark.integration


@pytest.fixture
def inspector_engine(test_database_url: SecretStr) -> Generator[AsyncEngine, None, None]:
    """Create and dispose a test engine for schema inspection calls."""
    configure_event_loop_policy()
    engine = create_engine(Settings(database_url=test_database_url))
    yield engine
    asyncio.run(engine.dispose())


def test_FR_001_list_tables_filters_to_allowed_schemas(inspector_engine: AsyncEngine) -> None:
    """List tables returns seed objects only from the configured public schema."""

    async def call_inspector() -> None:
        async with inspector_engine.connect() as connection:
            result = await list_tables(connection, ["public"], include_views=True)
            names = {table.name for table in result.tables}
            assert {"customers", "products", "orders", "order_items"}.issubset(names)
            assert "customer_order_totals" in names
            assert all(table.schema_name == "public" for table in result.tables)
            assert result.count == len(result.tables)

    asyncio.run(call_inspector())


def test_FR_002_describe_table_returns_seed_constraints_and_indexes(
    inspector_engine: AsyncEngine,
) -> None:
    """Table reflection includes columns, foreign keys, constraints, and indexes."""

    async def call_inspector() -> None:
        async with inspector_engine.connect() as connection:
            result = await describe_table(connection, ["public"], "orders")
            assert result.primary_key == ["id"]
            assert {column.name for column in result.columns} >= {
                "id",
                "customer_id",
                "created_at",
            }
            assert any(
                foreign_key.references.table == "customers" for foreign_key in result.foreign_keys
            )
            assert result.check_constraints
            assert result.indexes

    asyncio.run(call_inspector())


def test_FR_011_disallowed_schema_is_not_disclosed(inspector_engine: AsyncEngine) -> None:
    """Disallowed schema requests return generic errors without catalog names."""

    async def call_inspector() -> None:
        async with inspector_engine.connect() as connection:
            with pytest.raises(DataBridgeError) as error:
                await list_tables(connection, ["public"], schema="pg_catalog")
            assert error.value.category is ErrorCategory.UNDEFINED_OBJECT
            assert "pg_catalog" not in str(error.value)
            assert "pg_catalog" not in repr(error.value.context)

    asyncio.run(call_inspector())


def test_FR_002_unknown_table_has_allowed_name_suggestions(inspector_engine: AsyncEngine) -> None:
    """Unknown table suggestions are restricted to names visible in public."""

    async def call_inspector() -> None:
        async with inspector_engine.connect() as connection:
            with pytest.raises(DataBridgeError) as error:
                await describe_table(connection, ["public"], "custmers")
            assert error.value.category is ErrorCategory.UNDEFINED_OBJECT
            assert error.value.context is not None
            assert "customers" in error.value.context["suggestions"]

    asyncio.run(call_inspector())


def test_FR_003_schema_context_obeys_size_budget(inspector_engine: AsyncEngine) -> None:
    """Oversized context is explicitly truncated and remains within its byte budget."""

    async def call_inspector() -> None:
        async with inspector_engine.connect() as connection:
            result = await get_schema_context(
                connection,
                ["public"],
                max_response_bytes=1000,
                include_relationships=True,
            )
            assert result.truncated is True
            assert result.note is not None
            assert len(result.model_dump_json().encode("utf-8")) <= 1000

    asyncio.run(call_inspector())
