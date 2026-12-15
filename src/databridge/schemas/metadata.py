"""Pydantic output models for schema discovery tools (FR-001, FR-002, FR-003)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _OutputModel(BaseModel):
    """Base output model that rejects fields outside the public tool contract."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)


class ListTablesInput(BaseModel):
    """Validated list_tables arguments (FR-001, FR-011)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_name: str | None = Field(default=None, alias="schema", min_length=1, max_length=63)
    include_views: bool = True


class DescribeTableInput(BaseModel):
    """Validated describe_table arguments (FR-002, SEC-015)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    table: str = Field(min_length=1, max_length=63)
    schema_name: str | None = Field(default=None, alias="schema", min_length=1, max_length=63)


class GetSchemaContextInput(BaseModel):
    """Validated get_schema_context arguments (FR-003, FR-011)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_name: str | None = Field(default=None, alias="schema", min_length=1, max_length=63)
    tables: list[str] | None = None
    include_relationships: bool = True


class TableMetadata(_OutputModel):
    """One table or view in a list_tables response (FR-001)."""

    schema_name: str = Field(alias="schema")
    name: str
    type: Literal["table", "view"]
    comment: str | None = None
    approx_row_count: int | None = None


class ListTablesOutput(_OutputModel):
    """Structured list_tables success response (FR-001, FR-011)."""

    ok: Literal[True] = True
    schema_filter: str | None = None
    tables: list[TableMetadata]
    count: int


class ColumnMetadata(_OutputModel):
    """A reflected column in a describe_table response (FR-002)."""

    name: str
    type: str
    nullable: bool
    default: str | None = None
    comment: str | None = None


class ForeignKeyReference(_OutputModel):
    """The allowed-schema target of a foreign key (FR-002, FR-011)."""

    schema_name: str = Field(alias="schema")
    table: str
    columns: list[str]


class ForeignKeyMetadata(_OutputModel):
    """A reflected foreign key in a describe_table response (FR-002)."""

    name: str | None = None
    columns: list[str]
    references: ForeignKeyReference


class UniqueConstraintMetadata(_OutputModel):
    """A reflected uniqueness constraint (FR-002)."""

    name: str | None = None
    columns: list[str]


class CheckConstraintMetadata(_OutputModel):
    """A reflected check constraint (FR-002)."""

    name: str | None = None
    sqltext: str


class IndexMetadata(_OutputModel):
    """A reflected index (FR-002)."""

    name: str
    columns: list[str]
    unique: bool


class DescribeTableOutput(_OutputModel):
    """Structured describe_table success response (FR-002, SEC-015)."""

    ok: Literal[True] = True
    schema_name: str = Field(alias="schema")
    name: str
    type: Literal["table", "view"]
    comment: str | None = None
    columns: list[ColumnMetadata]
    primary_key: list[str]
    foreign_keys: list[ForeignKeyMetadata]
    unique_constraints: list[UniqueConstraintMetadata]
    check_constraints: list[CheckConstraintMetadata]
    indexes: list[IndexMetadata]


class SchemaContextColumn(_OutputModel):
    """Compact column summary for get_schema_context (FR-003)."""

    name: str
    type: str
    pk: bool = False
    fk: str | None = None


class SchemaContextTable(_OutputModel):
    """Compact table summary for get_schema_context (FR-003)."""

    name: str
    columns: list[SchemaContextColumn]


class RelationshipMetadata(_OutputModel):
    """Compact foreign-key relationship for get_schema_context (FR-003)."""

    from_: str = Field(alias="from")
    to: str

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        serialize_by_alias=True,
    )


class SchemaContextOutput(_OutputModel):
    """Structured, byte-bounded get_schema_context success response (FR-003)."""

    ok: Literal[True] = True
    dialect: Literal["postgresql"] = "postgresql"
    tables: list[SchemaContextTable]
    relationships: list[RelationshipMetadata]
    truncated: bool = False
    note: str | None = None
