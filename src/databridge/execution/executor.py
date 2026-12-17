"""Run one validated statement in a bounded read-only transaction (SEC-004/005/006)."""

from __future__ import annotations

import json
from time import perf_counter
from typing import Any, cast

from psycopg import adapters
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from databridge.config import Settings
from databridge.execution.results import Column, ResultPage, build_result_page
from databridge.security.rules import ValidatedQuery


def _column_type(type_code: object) -> str:
    """Map psycopg's verified PostgreSQL type OID to a registered type label (FR-005)."""
    try:
        oid = int(cast(Any, type_code))  # psycopg DB-API cursor.description type_code is an OID.
    except (TypeError, ValueError):
        return "unknown"
    info = adapters.types.get(oid)
    if info is None:
        return "unknown"
    return f"{info.name}[]" if info.array_oid == oid else info.name


def _fetch_bounded(
    connection: Connection,
    statement: str,
    parameters: dict[str, int],
    fetch_limit: int,
    *,
    stream_results: bool = True,
) -> tuple[list[Column], list[tuple[Any, ...]]]:
    """Stream and fetch no more than page_size+1 rows from a server-side cursor (SEC-006)."""
    executor = connection.execution_options(stream_results=True) if stream_results else connection
    result = executor.execute(text(statement), parameters)
    try:
        if not result.returns_rows:
            return [], []
        description = result.cursor.description if result.cursor is not None else None
        columns = [
            Column(name=str(column[0]), type=_column_type(column[1]))
            for column in (description or ())
        ]
        rows = [tuple(row) for row in result.fetchmany(fetch_limit)]
        return columns, rows
    finally:
        result.close()


def build_paged_statement(query: ValidatedQuery) -> str:
    """Paginate queries and pass deliberately bypassed unsafe roots to PostgreSQL unchanged."""
    generated = query.expression.sql(dialect="postgres", pretty=False)
    query_roots = {"Select", "Union", "Intersect", "Except"}
    if type(query.expression).__name__ not in query_roots:
        return generated
    if (
        type(query.expression).__name__ == "Select"
        and query.expression.args.get("into") is not None
    ):
        return generated
    # Generated SQL comes only from the validated AST; raw request text is never embedded.
    return (
        f"SELECT * FROM ({generated}) AS _databridge_page "  # noqa: S608
        "LIMIT :_databridge_limit OFFSET :_databridge_offset"
    )


def build_explain_statement(query: ValidatedQuery, *, verbose: bool = False) -> str:
    """Build server-owned EXPLAIN around regenerated validated SQL (FR-007, SEC-010)."""
    generated = query.expression.sql(dialect="postgres", pretty=False)
    option = ", VERBOSE TRUE" if verbose else ""
    return f"EXPLAIN (FORMAT JSON{option}) {generated}"


def _summarize_plan(plan: Any) -> dict[str, Any]:
    """Extract deterministic mechanical plan fields from PostgreSQL's JSON plan."""
    root = plan[0].get("Plan", {}) if isinstance(plan, list) and plan else {}
    nodes: list[str] = []
    sequential: list[str] = []
    indexes: list[str] = []
    stack = [root] if isinstance(root, dict) else []
    while stack:
        node = stack.pop()
        node_type = node.get("Node Type")
        relation = node.get("Schema", "")
        table = node.get("Relation Name", "")
        if isinstance(node_type, str):
            nodes.append(node_type)
            qualified = f"{relation}.{table}" if relation else str(table)
            if node_type == "Seq Scan" and qualified:
                sequential.append(qualified)
            if "Index" in node_type and qualified:
                indexes.append(qualified)
        children = node.get("Plans", [])
        if isinstance(children, list):
            stack.extend(reversed([child for child in children if isinstance(child, dict)]))
    return {
        "total_cost": root.get("Total Cost"),
        "plan_rows": root.get("Plan Rows"),
        "node_types": nodes,
        "seq_scans": sequential,
        "index_scans": indexes,
    }


async def explain_validated_query(
    engine: AsyncEngine, settings: Settings, query: ValidatedQuery, *, verbose: bool = False
) -> dict[str, Any]:
    """Return size-bounded JSON plan without executing the underlying query (FR-007)."""
    statement = build_explain_statement(query, verbose=verbose)
    started = perf_counter()
    async with engine.connect() as connection:
        try:
            await connection.exec_driver_sql("BEGIN READ ONLY")
            await connection.exec_driver_sql(
                f"SET LOCAL statement_timeout = '{settings.statement_timeout_ms}ms'"
            )
            await connection.exec_driver_sql(
                f"SET LOCAL lock_timeout = '{settings.lock_timeout_ms}ms'"
            )
            await connection.exec_driver_sql(_search_path_statement(engine, settings))
            result = await connection.execute(text(statement))
            plan = result.scalar_one()
        finally:
            await connection.rollback()
    output = {
        "ok": True,
        "plan": plan,
        "summary": _summarize_plan(plan),
        "analyze": False,
        "duration_ms": int((perf_counter() - started) * 1000),
    }
    if len(json.dumps(output, separators=(",", ":")).encode()) > settings.max_response_bytes:
        raise ValueError("Query plan exceeds the configured response limit.")
    return output


def _search_path_statement(engine: AsyncEngine, settings: Settings) -> str:
    """Quote configured schema identifiers with SQLAlchemy's installed dialect preparer."""
    preparer = engine.sync_engine.dialect.identifier_preparer
    schemas = [preparer.quote_schema(schema) for schema in settings.allowed_schemas]
    path = ", ".join(schemas) if schemas else "pg_catalog"
    return f"SET LOCAL search_path TO {path}"


async def execute_validated_query(
    engine: AsyncEngine,
    settings: Settings,
    query: ValidatedQuery,
    *,
    page: int = 1,
    page_size: int | None = None,
) -> ResultPage:
    """Execute one AST-regenerated query with server timeouts and bounded result rows (FR-004)."""
    requested_size = settings.default_page_size if page_size is None else page_size
    if page < 1 or requested_size < 1:
        raise ValueError("page and page_size must be positive integers")
    actual_size = min(requested_size, settings.max_page_size)
    offset = (page - 1) * actual_size
    if offset > 2**63 - 1:
        raise ValueError("page is too large")

    statement = build_paged_statement(query)
    root_type = type(query.expression).__name__
    is_query = root_type in {"Select", "Union", "Intersect", "Except"}
    if root_type == "Select" and query.expression.args.get("into") is not None:
        is_query = False
    started = perf_counter()
    async with engine.connect() as connection:
        try:
            # This must be the first database statement on the checked-out connection.
            await connection.exec_driver_sql("BEGIN READ ONLY")
            await connection.exec_driver_sql(
                f"SET LOCAL statement_timeout = '{settings.statement_timeout_ms}ms'"
            )
            await connection.exec_driver_sql(
                f"SET LOCAL lock_timeout = '{settings.lock_timeout_ms}ms'"
            )
            await connection.exec_driver_sql(
                "SET LOCAL idle_in_transaction_session_timeout = "
                f"'{settings.idle_in_transaction_session_timeout_ms}ms'"
            )
            await connection.exec_driver_sql(_search_path_statement(engine, settings))
            columns, rows = await connection.run_sync(
                lambda sync_connection: _fetch_bounded(
                    sync_connection,
                    statement,
                    {"_databridge_limit": actual_size + 1, "_databridge_offset": offset},
                    actual_size + 1,
                    stream_results=is_query,
                )
            )
        finally:
            await connection.rollback()

    elapsed_ms = int((perf_counter() - started) * 1000)
    return build_result_page(
        columns=columns,
        raw_rows=rows,
        page=page,
        page_size=actual_size,
        requested_page_size=requested_size,
        max_page_size=settings.max_page_size,
        max_response_bytes=settings.max_response_bytes,
        duration_ms=elapsed_ms,
    )
