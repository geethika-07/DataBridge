"""Structured schema model tests for FR-001, FR-002, FR-003, and FR-006."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from databridge.schemas.errors import DataBridgeError, ErrorCategory, ErrorEnvelope
from databridge.schemas.metadata import (
    DescribeTableInput,
    DescribeTableOutput,
    GetSchemaContextInput,
    ListTablesInput,
    ListTablesOutput,
    RelationshipMetadata,
    SchemaContextOutput,
)

pytestmark = pytest.mark.unit


def test_FR_006_error_envelope_matches_contract() -> None:
    """A DataBridgeError serializes to the nested error envelope from the tool spec."""
    error = DataBridgeError(
        ErrorCategory.UNDEFINED_OBJECT,
        "Table was not found in the allowed schemas.",
        hint="Use list_tables to see available tables.",
        context={"suggestions": ["customers"]},
    )

    payload = error.to_envelope().model_dump(mode="json", exclude_none=True)

    assert payload["ok"] is False
    assert payload["error"]["category"] == "UNDEFINED_OBJECT"
    assert payload["error"]["hint"] == "Use list_tables to see available tables."
    assert payload["error"]["context"] == {"suggestions": ["customers"]}
    assert payload["error"]["correlation_id"]


def test_FR_006_error_category_is_closed() -> None:
    """Unknown error categories are not accepted by the closed enum."""
    assert len(ErrorCategory) == 9
    with pytest.raises(ValueError):
        ErrorCategory("UNKNOWN")


def test_FR_006_error_envelope_rejects_extra_fields() -> None:
    """The public error model rejects undocumented top-level fields."""
    with pytest.raises(ValidationError):
        ErrorEnvelope.model_validate({"ok": False, "error": {}, "secret": "unexpected"})


def test_FR_001_list_tables_model_has_expected_shape() -> None:
    """The list_tables model exposes the documented success keys."""
    model = ListTablesOutput(tables=[], count=0)

    assert model.model_dump(exclude_none=True) == {
        "ok": True,
        "tables": [],
        "count": 0,
    }


def test_FR_001_list_tables_input_uses_schema_alias_and_defaults() -> None:
    """The MCP input schema accepts the public `schema` key and defaults view listing on."""
    model = ListTablesInput.model_validate({"schema": "public"})

    assert model.schema_name == "public"
    assert model.include_views is True


def test_FR_002_describe_table_input_bounds_identifiers() -> None:
    """Metadata identifiers are limited to PostgreSQL's 63-character identifier length."""
    with pytest.raises(ValidationError):
        DescribeTableInput.model_validate({"table": "x" * 64})


def test_FR_003_schema_context_input_accepts_table_subset() -> None:
    """The context input preserves an optional list of requested table names."""
    model = GetSchemaContextInput.model_validate({"tables": ["customers", "orders"]})

    assert model.tables == ["customers", "orders"]


def test_FR_002_describe_table_model_has_expected_shape() -> None:
    """The describe_table model contains each documented metadata group."""
    model = DescribeTableOutput(
        schema="public",
        name="customers",
        type="table",
        columns=[],
        primary_key=["id"],
        foreign_keys=[],
        unique_constraints=[],
        check_constraints=[],
        indexes=[],
    )

    assert set(model.model_dump(exclude_none=True)) == {
        "ok",
        "schema",
        "name",
        "type",
        "columns",
        "primary_key",
        "foreign_keys",
        "unique_constraints",
        "check_constraints",
        "indexes",
    }


def test_FR_003_relationship_uses_contract_from_key() -> None:
    """Python-safe field naming still serializes the JSON key as `from`."""
    relationship = RelationshipMetadata.model_validate(
        {"from": "orders.customer_id", "to": "customers.id"}
    )

    assert relationship.model_dump(mode="json")["from"] == "orders.customer_id"


def test_FR_003_schema_context_model_has_postgresql_dialect() -> None:
    """The context response fixes the dialect and truncation defaults."""
    model = SchemaContextOutput(tables=[], relationships=[])

    assert model.dialect == "postgresql"
    assert model.truncated is False
