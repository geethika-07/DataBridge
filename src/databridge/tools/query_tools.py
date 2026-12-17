"""FastMCP registration for validated, bounded SQL execution (FR-004/005/006)."""

from __future__ import annotations

import json
import logging
from time import perf_counter
from typing import Any, cast

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import ValidationError

from databridge.audit import write_query_audit
from databridge.execution.errors import map_database_error
from databridge.execution.executor import execute_validated_query, explain_validated_query
from databridge.execution.results import ResponseBudgetError
from databridge.schemas.errors import ErrorCategory, ErrorDetails, ErrorEnvelope
from databridge.schemas.query import ExecuteQueryInput
from databridge.security.policy import SecurityPolicy
from databridge.security.rules import QueryRejected
from databridge.security.validator import validate
from databridge.tools.schema_tools import AppState

logger = logging.getLogger(__name__)
_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
)
_DESCRIPTION = (
    "Run one PostgreSQL SELECT or set query and return a bounded page. Only allowlisted "
    "functions and configured schemas are available; writes, locks, system catalogs, and "
    "unsupported syntax are rejected. Query length, runtime, page rows, and response bytes "
    "are limited. Use list_tables or describe_table for object names; fix QUERY_REJECTED or "
    "UNDEFINED_OBJECT errors before retrying; add filters or LIMIT after TIMEOUT."
)
_EXPLAIN_DESCRIPTION = (
    "Show the PostgreSQL plan for one validated read-only SELECT without running it. "
    "The server adds EXPLAIN (FORMAT JSON); ANALYZE is never used. Use the summary to inspect "
    "scan types and estimated cost, then use execute_query to retrieve bounded rows."
)


def _tool_error(envelope: ErrorEnvelope) -> CallToolResult:
    """Return the JSON envelope directly with MCP isError semantics (FR-006)."""
    body = envelope.model_dump(mode="json")
    serialized = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    return CallToolResult(
        content=[TextContent(type="text", text=serialized)],
        structuredContent=body,
        isError=True,
    )


def _invalid_input(error: ValidationError) -> ErrorEnvelope:
    """Create a non-echoing argument error (FR-006, SEC-011)."""
    fields = sorted(
        {
            str(location[0])
            for item in error.errors(include_input=False)
            if (location := item.get("loc"))
        }
    )
    detail = ", ".join(fields) if fields else "arguments"
    return ErrorEnvelope(
        error=ErrorDetails(
            category=ErrorCategory.INVALID_ARGUMENT,
            message=f"Invalid query tool input for: {detail}.",
            hint="Provide SQL text and positive integer page values.",
        )
    )


def _rejected_query(rejected: QueryRejected) -> ErrorEnvelope:
    """Explain the rule and permitted query shape without teaching a bypass (SEC-011/012)."""
    return ErrorEnvelope(
        error=ErrorDetails(
            category=ErrorCategory.QUERY_REJECTED,
            message=(
                f"{rejected.rule_id.value}: {rejected.message} "
                "Only one read-only SELECT or set operation is permitted."
            ),
            rule_id=rejected.rule_id.value,
        )
    )


def register_query_tools(server: FastMCP[AppState]) -> None:
    """Register execute_query with validator, executor, and bounded result serialization."""

    @server.tool(
        name="execute_query",
        description=_DESCRIPTION,
        annotations=_ANNOTATIONS,
        structured_output=True,
    )
    async def execute_query_tool(
        context: Context[Any, Any, Any],
        sql: str,
        page: int = 1,
        page_size: int | None = None,
    ) -> dict[str, Any]:
        """Validate and execute one bounded page of a read-only SQL query (FR-004/005)."""
        started = perf_counter()
        state = cast(AppState, context.request_context.lifespan_context)
        try:
            arguments = ExecuteQueryInput.model_validate(
                {"sql": sql, "page": page, "page_size": page_size}
            )
        except ValidationError as error:
            envelope = _invalid_input(error)
            write_query_audit(
                state.settings.audit_log_path,
                tool="execute_query",
                query=sql,
                status="error",
                duration_ms=int((perf_counter() - started) * 1000),
                category=envelope.error.category.value,
                correlation_id=envelope.error.correlation_id,
            )
            return cast(dict[str, Any], _tool_error(envelope))

        policy = SecurityPolicy.from_settings(state.settings)
        validation = validate(arguments.sql, policy)
        if isinstance(validation, QueryRejected):
            envelope = _rejected_query(validation)
            write_query_audit(
                state.settings.audit_log_path,
                tool="execute_query",
                query=sql,
                status="rejected",
                duration_ms=int((perf_counter() - started) * 1000),
                category="QUERY_REJECTED",
                rule_id=validation.rule_id.value,
                correlation_id=envelope.error.correlation_id,
            )
            return cast(dict[str, Any], _tool_error(envelope))

        try:
            result = await execute_validated_query(
                state.engine,
                state.settings,
                validation,
                page=arguments.page,
                page_size=arguments.page_size,
            )
            write_query_audit(
                state.settings.audit_log_path,
                tool="execute_query",
                query=sql,
                status="success",
                duration_ms=result.duration_ms,
                row_count=result.row_count,
            )
            return result.as_dict()
        except ResponseBudgetError:
            envelope = ErrorEnvelope(
                error=ErrorDetails(
                    category=ErrorCategory.DATA_ERROR,
                    message="Query result metadata exceeds the configured response limit.",
                )
            )
            write_query_audit(
                state.settings.audit_log_path,
                tool="execute_query",
                query=sql,
                status="error",
                duration_ms=int((perf_counter() - started) * 1000),
                category=envelope.error.category.value,
                correlation_id=envelope.error.correlation_id,
            )
            return cast(dict[str, Any], _tool_error(envelope))
        except Exception as error:
            logger.debug("execute_query failed; mapping a sanitized error response.")
            envelope = map_database_error(error)
            write_query_audit(
                state.settings.audit_log_path,
                tool="execute_query",
                query=sql,
                status="error",
                duration_ms=int((perf_counter() - started) * 1000),
                category=envelope.error.category.value,
                correlation_id=envelope.error.correlation_id,
            )
            return cast(dict[str, Any], _tool_error(envelope))

    @server.tool(
        name="explain_query",
        description=_EXPLAIN_DESCRIPTION,
        annotations=_ANNOTATIONS,
        structured_output=True,
    )
    async def explain_query_tool(
        context: Context[Any, Any, Any], sql: str, verbose: bool = False
    ) -> dict[str, Any]:
        """Return a bounded PostgreSQL JSON plan for validated SQL (FR-007, SEC-010)."""
        started = perf_counter()
        state = cast(AppState, context.request_context.lifespan_context)
        try:
            arguments = ExecuteQueryInput.model_validate({"sql": sql, "page": 1, "page_size": 1})
        except ValidationError as error:
            envelope = _invalid_input(error)
            write_query_audit(
                state.settings.audit_log_path,
                tool="explain_query",
                query=sql,
                status="error",
                duration_ms=int((perf_counter() - started) * 1000),
                category=envelope.error.category.value,
                correlation_id=envelope.error.correlation_id,
            )
            return cast(dict[str, Any], _tool_error(envelope))
        validation = validate(arguments.sql, SecurityPolicy.from_settings(state.settings))
        if isinstance(validation, QueryRejected):
            envelope = _rejected_query(validation)
            write_query_audit(
                state.settings.audit_log_path,
                tool="explain_query",
                query=sql,
                status="rejected",
                duration_ms=int((perf_counter() - started) * 1000),
                category="QUERY_REJECTED",
                rule_id=validation.rule_id.value,
                correlation_id=envelope.error.correlation_id,
            )
            return cast(dict[str, Any], _tool_error(envelope))
        try:
            result = await explain_validated_query(
                state.engine, state.settings, validation, verbose=verbose
            )
            write_query_audit(
                state.settings.audit_log_path,
                tool="explain_query",
                query=sql,
                status="success",
                duration_ms=result["duration_ms"],
                row_count=0,
            )
            return result
        except Exception as error:
            envelope = map_database_error(error)
            write_query_audit(
                state.settings.audit_log_path,
                tool="explain_query",
                query=sql,
                status="error",
                duration_ms=int((perf_counter() - started) * 1000),
                category=envelope.error.category.value,
                correlation_id=envelope.error.correlation_id,
            )
            return cast(dict[str, Any], _tool_error(envelope))
