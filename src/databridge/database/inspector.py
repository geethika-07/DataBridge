"""Allowed-schema PostgreSQL metadata inspection (FR-001, FR-002, FR-003, SEC-015)."""

from __future__ import annotations

import difflib
from collections.abc import Sequence

from sqlalchemy import Connection, Inspector, inspect, text
from sqlalchemy.ext.asyncio import AsyncConnection

from databridge.schemas.errors import DataBridgeError, ErrorCategory
from databridge.schemas.metadata import (
    CheckConstraintMetadata,
    ColumnMetadata,
    DescribeTableOutput,
    ForeignKeyMetadata,
    ForeignKeyReference,
    IndexMetadata,
    ListTablesOutput,
    RelationshipMetadata,
    SchemaContextColumn,
    SchemaContextOutput,
    SchemaContextTable,
    TableMetadata,
    UniqueConstraintMetadata,
)

_APPROX_ROW_COUNTS = text(
    """
    SELECT
        relation.relname,
        CASE
            WHEN relation.reltuples < 0 THEN NULL
            ELSE round(relation.reltuples)::bigint
        END AS approx_row_count
    FROM pg_class AS relation
    JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
    WHERE namespace.nspname = :schema_name
      AND relation.relkind IN ('r', 'p')
    """
)


def _undefined_schema(allowed_schemas: Sequence[str]) -> DataBridgeError:
    """Build a generic schema error whose suggestions disclose allowlisted names only."""
    return DataBridgeError(
        ErrorCategory.UNDEFINED_OBJECT,
        "Schema was not found in the allowed schemas.",
        context={"suggestions": sorted(set(allowed_schemas))[:3]},
    )


def _undefined_table(table: str, candidates: Sequence[str]) -> DataBridgeError:
    """Build an undefined-table error with suggestions from visible schemas only."""
    suggestions = difflib.get_close_matches(
        table,
        sorted(set(candidates)),
        n=3,
        cutoff=0.4,
    )
    return DataBridgeError(
        ErrorCategory.UNDEFINED_OBJECT,
        "Table was not found in the allowed schemas.",
        context={"suggestions": suggestions},
    )


def _existing_schemas(
    inspector: Inspector,
    allowed_schemas: Sequence[str],
    requested_schema: str | None,
) -> list[str]:
    """Resolve only explicitly allowed schema names through Inspector values."""
    allowed = sorted(set(allowed_schemas))
    if requested_schema is not None and requested_schema not in allowed:
        raise _undefined_schema(allowed)

    targets = [requested_schema] if requested_schema is not None else allowed
    existing = [schema for schema in targets if schema is not None and inspector.has_schema(schema)]
    if requested_schema is not None and not existing:
        raise _undefined_schema(allowed)
    return existing


def _visible_names(inspector: Inspector, schema: str, include_views: bool) -> dict[str, str]:
    """List table/view identifiers in one schema using Inspector APIs."""
    names = dict.fromkeys(inspector.get_table_names(schema=schema), "table")
    if include_views:
        names.update(dict.fromkeys(inspector.get_view_names(schema=schema), "view"))
    return names


def _approx_row_counts(connection: Connection, schema: str) -> dict[str, int | None]:
    """Fetch approximate counts with a fixed query and a bound schema parameter."""
    counts: dict[str, int | None] = {}
    rows = connection.execute(_APPROX_ROW_COUNTS, {"schema_name": schema})
    for row in rows:
        raw_count = row[1]
        counts[str(row[0])] = int(raw_count) if raw_count is not None else None
    return counts


def _table_comment(inspector: Inspector, table: str, schema: str) -> str | None:
    """Read one table or view comment through SQLAlchemy Inspector."""
    return inspector.get_table_comment(table, schema=schema).get("text")


async def list_tables(
    connection: AsyncConnection,
    allowed_schemas: Sequence[str],
    schema: str | None = None,
    include_views: bool = True,
) -> ListTablesOutput:
    """Return deterministically ordered tables/views from allowed schemas (FR-001, FR-011)."""

    def collect(sync_connection: Connection) -> ListTablesOutput:
        inspector = inspect(sync_connection)
        schemas = _existing_schemas(inspector, allowed_schemas, schema)
        tables: list[TableMetadata] = []
        for schema_name in schemas:
            names = _visible_names(inspector, schema_name, include_views)
            row_counts = _approx_row_counts(sync_connection, schema_name)
            for table_name, table_type in names.items():
                tables.append(
                    TableMetadata(
                        schema=schema_name,
                        name=table_name,
                        type=table_type,  # type: ignore[arg-type]
                        comment=_table_comment(inspector, table_name, schema_name),
                        approx_row_count=row_counts.get(table_name)
                        if table_type == "table"
                        else None,
                    )
                )
        tables.sort(key=lambda table: (table.schema_name, table.name))
        return ListTablesOutput(schema_filter=schema, tables=tables, count=len(tables))

    return await connection.run_sync(collect)


def _describe_table_sync(
    inspector: Inspector,
    table: str,
    schema: str,
    allowed_schemas: Sequence[str],
) -> DescribeTableOutput:
    """Build a table description from Inspector methods without interpolated identifiers."""
    names = _visible_names(inspector, schema, include_views=True)
    if table not in names:
        raise _undefined_table(table, list(names))

    columns = [
        ColumnMetadata(
            name=str(column["name"]),
            type=str(column["type"]),
            nullable=bool(column["nullable"]),
            default=(str(column["default"]) if column.get("default") is not None else None),
            comment=column.get("comment"),
        )
        for column in inspector.get_columns(table, schema=schema)
    ]
    primary_key_data = inspector.get_pk_constraint(table, schema=schema)
    primary_key = [str(name) for name in primary_key_data.get("constrained_columns") or []]

    allowed = set(allowed_schemas)
    foreign_keys: list[ForeignKeyMetadata] = []
    for foreign_key in inspector.get_foreign_keys(table, schema=schema):
        target_schema = foreign_key.get("referred_schema") or schema
        if target_schema not in allowed:
            continue
        foreign_keys.append(
            ForeignKeyMetadata(
                name=foreign_key.get("name"),
                columns=[str(name) for name in foreign_key.get("constrained_columns") or []],
                references=ForeignKeyReference(
                    schema=target_schema,
                    table=str(foreign_key.get("referred_table") or ""),
                    columns=[str(name) for name in foreign_key.get("referred_columns") or []],
                ),
            )
        )
    foreign_keys.sort(key=lambda item: (item.name or "", item.columns))

    unique_constraints = [
        UniqueConstraintMetadata(
            name=constraint.get("name"),
            columns=[str(name) for name in constraint.get("column_names") or []],
        )
        for constraint in inspector.get_unique_constraints(table, schema=schema)
    ]
    unique_constraints.sort(key=lambda item: (item.name or "", item.columns))

    check_constraints = [
        CheckConstraintMetadata(
            name=constraint.get("name"),
            sqltext=str(constraint.get("sqltext") or ""),
        )
        for constraint in inspector.get_check_constraints(table, schema=schema)
    ]
    check_constraints.sort(key=lambda item: (item.name or "", item.sqltext))

    indexes = [
        IndexMetadata(
            name=str(index.get("name") or ""),
            columns=[str(name) for name in index.get("column_names") or [] if name is not None],
            unique=bool(index.get("unique", False)),
        )
        for index in inspector.get_indexes(table, schema=schema)
    ]
    indexes.sort(key=lambda item: item.name)

    return DescribeTableOutput(
        schema=schema,
        name=table,
        type=names[table],  # type: ignore[arg-type]
        comment=_table_comment(inspector, table, schema),
        columns=columns,
        primary_key=primary_key,
        foreign_keys=foreign_keys,
        unique_constraints=unique_constraints,
        check_constraints=check_constraints,
        indexes=indexes,
    )


async def describe_table(
    connection: AsyncConnection,
    allowed_schemas: Sequence[str],
    table: str,
    schema: str | None = None,
) -> DescribeTableOutput:
    """Return complete metadata for one allowed table or view (FR-002, SEC-015)."""
    default_schema = schema if schema is not None else next(iter(allowed_schemas), None)
    if default_schema is None:
        raise _undefined_schema(allowed_schemas)

    def collect(sync_connection: Connection) -> DescribeTableOutput:
        inspector = inspect(sync_connection)
        schemas = _existing_schemas(inspector, allowed_schemas, default_schema)
        return _describe_table_sync(inspector, table, schemas[0], allowed_schemas)

    return await connection.run_sync(collect)


def _json_size(model: SchemaContextOutput) -> int:
    """Measure the compact UTF-8 JSON representation returned to callers."""
    return len(model.model_dump_json().encode("utf-8"))


def _bounded_context(context: SchemaContextOutput, max_response_bytes: int) -> SchemaContextOutput:
    """Drop trailing table summaries until the response fits the configured byte cap."""
    if _json_size(context) <= max_response_bytes:
        return context

    retained_tables = list(context.tables)
    note = "Use describe_table for details of omitted tables."
    while retained_tables:
        retained_tables.pop()
        retained_names = {table.name for table in retained_tables}
        relationships = [
            relationship
            for relationship in context.relationships
            if relationship.from_.split(".", 1)[0] in retained_names
            and relationship.to.split(".", 1)[0] in retained_names
        ]
        bounded = SchemaContextOutput(
            tables=retained_tables,
            relationships=relationships,
            truncated=True,
            note=note,
        )
        if _json_size(bounded) <= max_response_bytes:
            return bounded

    return SchemaContextOutput(
        tables=[],
        relationships=[],
        truncated=True,
        note=note,
    )


async def get_schema_context(
    connection: AsyncConnection,
    allowed_schemas: Sequence[str],
    max_response_bytes: int,
    schema: str | None = None,
    tables: Sequence[str] | None = None,
    include_relationships: bool = True,
) -> SchemaContextOutput:
    """Return a deterministic, allowed-schema overview within a byte budget (FR-003)."""

    def collect(sync_connection: Connection) -> SchemaContextOutput:
        inspector = inspect(sync_connection)
        schemas = _existing_schemas(inspector, allowed_schemas, schema)
        visible: list[tuple[str, str, str]] = []
        for schema_name in schemas:
            visible.extend(
                (schema_name, name, table_type)
                for name, table_type in _visible_names(inspector, schema_name, True).items()
            )
        visible.sort(key=lambda item: (item[0], item[1]))

        if tables is not None:
            visible_names = {name for _, name, _ in visible}
            missing = sorted(set(tables) - visible_names)
            if missing:
                raise _undefined_table(missing[0], sorted(visible_names))
            requested = set(tables)
            visible = [item for item in visible if item[1] in requested]

        schema_tables: list[SchemaContextTable] = []
        relationship_keys: set[tuple[str, str]] = set()
        allowed = set(allowed_schemas)
        for schema_name, table_name, _table_type in visible:
            primary_key_data = inspector.get_pk_constraint(table_name, schema=schema_name)
            primary_key = set(primary_key_data.get("constrained_columns") or [])
            foreign_key_columns: dict[str, str] = {}
            if include_relationships:
                for foreign_key in inspector.get_foreign_keys(table_name, schema=schema_name):
                    target_schema = foreign_key.get("referred_schema") or schema_name
                    if target_schema not in allowed:
                        continue
                    target_table = str(foreign_key.get("referred_table") or "")
                    source_columns = foreign_key.get("constrained_columns") or []
                    target_columns = foreign_key.get("referred_columns") or []
                    for source_column, target_column in zip(
                        source_columns,
                        target_columns,
                        strict=True,
                    ):
                        if source_column is None or target_column is None:
                            continue
                        foreign_key_columns[str(source_column)] = f"{target_table}.{target_column}"
                        relationship_keys.add(
                            (
                                f"{table_name}.{source_column}",
                                f"{target_table}.{target_column}",
                            )
                        )

            column_models = [
                SchemaContextColumn(
                    name=str(column["name"]),
                    type=str(column["type"]),
                    pk=str(column["name"]) in primary_key,
                    fk=foreign_key_columns.get(str(column["name"])),
                )
                for column in inspector.get_columns(table_name, schema=schema_name)
            ]
            schema_tables.append(SchemaContextTable(name=table_name, columns=column_models))

        relationship_models = [
            RelationshipMetadata.model_validate({"from": source, "to": target})
            for source, target in sorted(relationship_keys)
        ]
        context = SchemaContextOutput(
            tables=schema_tables,
            relationships=relationship_models,
        )
        return _bounded_context(context, max_response_bytes)

    return await connection.run_sync(collect)
