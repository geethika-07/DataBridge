"""FastMCP registrations for schema discovery tools (FR-001-003, FR-011, SEC-015)."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

from databridge.config import Settings
from databridge.database.inspector import describe_table, get_schema_context, list_tables
from databridge.schemas.errors import DataBridgeError, ErrorCategory
from databridge.schemas.metadata import (
    DescribeTableInput,
    GetSchemaContextInput,
    ListTablesInput,
)

logger = logging.getLogger(__name__)
_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
)


class AppState:
    """Lifespan state shared by MCP handlers (FR-010, SEC-003)."""

    def __init__(self, settings: Settings, engine: AsyncEngine) -> None:
        self.settings = settings
        self.engine = engine


def _invalid_input(error: ValidationError) -> DataBridgeError:
    """Convert Pydantic failures without exposing rejected values (FR-006, SEC-011)."""
    fields = sorted(
        {
            str(location[0])
            for item in error.errors(include_input=False)
            if (location := item.get("loc"))
        }
    )
    detail = ", ".join(fields) if fields else "arguments"
    return DataBridgeError(
        ErrorCategory.INVALID_ARGUMENT,
        f"Invalid tool input for: {detail}.",
        hint="Check the tool input schema and retry with valid values.",
    )


def _unexpected_error() -> DataBridgeError:
    """Create a generic, non-leaking internal error for unexpected failures (NFR-009)."""
    error = DataBridgeError(
        ErrorCategory.INTERNAL_ERROR,
        "An unexpected server error occurred.",
        hint="Retry the request; if it continues, check the server stderr log.",
    )
    logger.error("Unexpected schema tool failure; returning a sanitized error envelope.")
    return error


def _state(context: Context[Any, Any, Any]) -> AppState:
    """Get initialized process state from the FastMCP lifespan (FR-010)."""
    return cast(AppState, context.request_context.lifespan_context)


async def _run_tool(
    operation: Callable[[], Awaitable[dict[str, Any]]],
) -> dict[str, Any] | CallToolResult:
    """Run one metadata operation and shape errors as MCP tool failures (FR-006)."""
    try:
        return await operation()
    except DataBridgeError as error:
        return _error_result(error)
    except ValidationError as error:
        return _error_result(_invalid_input(error))
    except Exception:
        return _error_result(_unexpected_error())


def _error_result(error: DataBridgeError) -> CallToolResult:
    """Return the public error envelope without FastMCP's exception prefix (FR-006)."""
    body = error.to_envelope().model_dump(mode="json")
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(body, separators=(",", ":")))],
        structuredContent=body,
        isError=True,
    )


def _success_payload(model: Any) -> dict[str, Any]:
    """Serialize a Pydantic output with the public JSON aliases (FR-001-003)."""
    return cast(dict[str, Any], model.model_dump(mode="json", by_alias=True))


def register_schema_tools(server: FastMCP[AppState]) -> None:
    """Register the three allowlisted schema discovery tools (FR-001-003, FR-011)."""

    @server.tool(
        name="list_tables",
        description=(
            "List tables and optionally views in an allowed PostgreSQL schema. "
            "Use this first to discover available objects; a schema outside the configured "
            "allowlist returns UNDEFINED_OBJECT."
        ),
        annotations=_ANNOTATIONS,
        structured_output=True,
    )
    async def list_tables_tool(
        context: Context[Any, Any, Any],
        schema: str | None = None,
        include_views: bool = True,
    ) -> dict[str, Any]:
        """Discover allowed PostgreSQL tables and views (FR-001, FR-011)."""

        async def operation() -> dict[str, Any]:
            state = _state(context)
            arguments = ListTablesInput.model_validate(
                {"schema": schema, "include_views": include_views}
            )
            async with state.engine.connect() as connection:
                try:
                    result = await list_tables(
                        connection,
                        state.settings.allowed_schemas,
                        schema=arguments.schema_name,
                        include_views=arguments.include_views,
                    )
                    return _success_payload(result)
                finally:
                    await connection.rollback()

        return cast(dict[str, Any], await _run_tool(operation))

    @server.tool(
        name="describe_table",
        description=(
            "Return columns, keys, constraints, indexes, defaults, and comments for one "
            "allowed table or view. If the name is unknown, use the suggested names or "
            "call list_tables."
        ),
        annotations=_ANNOTATIONS,
        structured_output=True,
    )
    async def describe_table_tool(
        context: Context[Any, Any, Any],
        table: str,
        schema: str | None = None,
    ) -> dict[str, Any]:
        """Describe one allowed PostgreSQL table or view (FR-002, SEC-015)."""

        async def operation() -> dict[str, Any]:
            state = _state(context)
            arguments = DescribeTableInput.model_validate({"table": table, "schema": schema})
            async with state.engine.connect() as connection:
                try:
                    result = await describe_table(
                        connection,
                        state.settings.allowed_schemas,
                        table=arguments.table,
                        schema=arguments.schema_name,
                    )
                    return _success_payload(result)
                finally:
                    await connection.rollback()

        return cast(dict[str, Any], await _run_tool(operation))

    @server.tool(
        name="get_schema_context",
        description=(
            "Return a compact overview of allowed tables, columns, and foreign-key "
            "relationships for writing SQL. If the response is truncated, call "
            "describe_table for omitted details."
        ),
        annotations=_ANNOTATIONS,
        structured_output=True,
    )
    async def get_schema_context_tool(
        context: Context[Any, Any, Any],
        schema: str | None = None,
        tables: list[str] | None = None,
        include_relationships: bool = True,
    ) -> dict[str, Any]:
        """Return bounded allowed-schema context for SQL generation (FR-003)."""

        async def operation() -> dict[str, Any]:
            state = _state(context)
            arguments = GetSchemaContextInput.model_validate(
                {
                    "schema": schema,
                    "tables": tables,
                    "include_relationships": include_relationships,
                }
            )
            async with state.engine.connect() as connection:
                try:
                    result = await get_schema_context(
                        connection,
                        state.settings.allowed_schemas,
                        state.settings.max_response_bytes,
                        schema=arguments.schema_name,
                        tables=arguments.tables,
                        include_relationships=arguments.include_relationships,
                    )
                    return _success_payload(result)
                finally:
                    await connection.rollback()

        return cast(dict[str, Any], await _run_tool(operation))
