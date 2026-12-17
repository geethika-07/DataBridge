"""Run one validated statement in a bounded read-only transaction (SEC-004/005/006)."""

from __future__ import annotations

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
