"""Seed and grant integration checks (SEC-003, FR-001, FR-002, FR-003)."""

from __future__ import annotations

import asyncio
from collections.abc import Generator

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from databridge.config import Settings
from databridge.database.engine import create_engine
from databridge.database.event_loop import configure_event_loop_policy

pytestmark = pytest.mark.integration


@pytest.fixture
def read_only_engine(test_database_url: SecretStr) -> Generator[AsyncEngine, None, None]:
    """Create an engine using the configured read-only test role."""
    configure_event_loop_policy()
    engine = create_engine(Settings(database_url=test_database_url))
    yield engine
    asyncio.run(engine.dispose())


def test_SEC_003_read_only_role_can_select_all_seeded_tables(
    read_only_engine: AsyncEngine,
) -> None:
    """The runtime role can read every seeded table and expected seed counts exist."""

    async def check_counts() -> None:
        async with read_only_engine.connect() as connection:
            result = await connection.execute(
                text(
                    "SELECT "
                    "(SELECT count(*) FROM public.customers), "
                    "(SELECT count(*) FROM public.products), "
                    "(SELECT count(*) FROM public.orders), "
                    "(SELECT count(*) FROM public.order_items)"
                )
            )
            assert tuple(result.one()) == (1200, 60, 5000, 15000)

    asyncio.run(check_counts())
