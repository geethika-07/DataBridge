"""FastMCP stdio bootstrap and database lifecycle (FR-010, NFR-006, SEC-003)."""

from __future__ import annotations

import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP

from databridge.config import ConfigError, Settings, load_settings
from databridge.database.engine import (
    StartupCheckError,
    create_engine,
    verify_role_safety,
)
from databridge.database.event_loop import configure_event_loop_policy
from databridge.tools.query_tools import register_query_tools
from databridge.tools.schema_tools import AppState, register_schema_tools

logger = logging.getLogger(__name__)


@asynccontextmanager
async def app_lifespan(_server: FastMCP[AppState]) -> AsyncIterator[AppState]:
    """Start only after settings, connectivity, and least-privilege checks pass (SEC-003)."""
    engine = None
    try:
        settings: Settings = load_settings()
        engine = create_engine(settings)
        async with engine.connect() as connection:
            await verify_role_safety(connection, settings.allowed_schemas)
    except (ConfigError, StartupCheckError) as error:
        logger.error("DataBridge startup refused: %s", error)
        if engine is not None:
            await engine.dispose()
        raise RuntimeError(f"DataBridge startup refused: {error}") from None
    except Exception:
        logger.error("DataBridge startup refused: database connection or role-safety check failed.")
        if engine is not None:
            await engine.dispose()
        raise RuntimeError(
            "DataBridge startup refused: database connection check failed."
        ) from None

    try:
        yield AppState(settings, engine)
    finally:
        await engine.dispose()


def create_server() -> FastMCP[AppState]:
    """Create the high-level stdio server and register schema tools (FR-001-003, FR-010)."""
    server = FastMCP[AppState](
        name="DataBridge",
        lifespan=app_lifespan,
        log_level="INFO",
    )
    register_schema_tools(server)
    register_query_tools(server)
    return server


def main() -> None:
    """Run DataBridge over stdio, reserving stdout for MCP frames (FR-010, NFR-006)."""
    configure_event_loop_policy()
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
