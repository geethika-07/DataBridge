"""Policy data and immutable denial tests (VAL-007, VAL-008, VAL-009, VAL-011)."""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from databridge.config import Settings
from databridge.security.policy import (
    ALLOWED_FUNCTIONS,
    ALLOWED_NODE_TYPES,
    HARD_DENIED_FUNCTIONS,
    SecurityPolicy,
)
from databridge.security.rules import QueryRejected, RuleId, ValidatedQuery
from databridge.security.validator import validate

pytestmark = pytest.mark.unit


def _settings(**overrides: object) -> Settings:
    """Build isolated validated settings for pure security policy tests (FR-009)."""
    return Settings(
        database_url=SecretStr("postgresql+psycopg://test:placeholder@localhost/db"),
        **overrides,
    )


def test_VAL_007_policy_denylist_is_immutable_and_not_a_setting() -> None:
    """Runtime config cannot replace or mutate the non-overridable denylist (SEC-008)."""
    policy = SecurityPolicy.from_settings(_settings())

    assert policy.hard_denied_functions is HARD_DENIED_FUNCTIONS
    assert isinstance(policy.hard_denied_functions, frozenset)
    assert isinstance(SecurityPolicy.hard_denied_function_prefixes, frozenset)
    assert "set_config" in policy.hard_denied_functions
    assert any(name.startswith("pg_sleep") for name in SecurityPolicy.hard_denied_function_prefixes)
    with pytest.raises(AttributeError):
        policy.hard_denied_functions.add("pg_sleep")  # type: ignore[attr-defined]


def test_VAL_008_policy_has_explicit_function_and_node_allowlists() -> None:
    """Function and node allowlists are fixed data, not permissive fallback rules (SEC-012)."""
    policy = SecurityPolicy.from_settings(_settings())

    assert policy.allowed_functions is ALLOWED_FUNCTIONS
    assert policy.node_type_allowlist is ALLOWED_NODE_TYPES
    assert {"Select", "Union", "CTE", "Table", "Column"} <= policy.node_type_allowlist
    assert {"count", "lower", "row_number", "generate_series"} <= policy.allowed_functions
    assert "unknown_user_function" not in policy.allowed_functions


def test_VAL_009_policy_has_catalog_blocklist_and_no_implicit_catalog_allowlist() -> None:
    """Sensitive names and implicit catalog schemas are denied by default (SEC-014)."""
    policy = SecurityPolicy.from_settings(_settings())

    assert isinstance(policy.blocked_relations, frozenset)
    assert {
        "pg_authid",
        "pg_shadow",
        "pg_user_mapping",
        "pg_largeobject",
        "pg_file_settings",
        "pg_hba_file_rules",
        "pg_stat_activity",
    } <= policy.blocked_relations
    assert policy.allowed_catalog_relations == frozenset()


def test_VAL_011_policy_loads_schema_and_query_limit_from_settings() -> None:
    """Only the configured schema set and maximum query length are runtime inputs (FR-011)."""
    policy = SecurityPolicy.from_settings(
        _settings(allowed_schemas=["Public", "sales"], max_query_length=321)
    )

    assert policy.allowed_schemas == frozenset({"public", "sales"})
    assert policy.max_query_length == 321


def test_VAL_012_rule_id_is_present_for_explain_tool_policy() -> None:
    """The reserved EXPLAIN option rule remains stable although query roots reject EXPLAIN."""
    rejected = QueryRejected(RuleId.VAL_012)

    assert rejected.rule_id.value == "VAL-012"
    assert rejected.message == "The requested EXPLAIN options are not allowed."


def test_SEC_011_rejection_message_does_not_echo_attacker_text() -> None:
    """Rejected SQL and its literal values are never retained in the public result."""
    attack = "SELECT pg_read_file('/private/very-secret-path')"
    result = validate(attack, SecurityPolicy.from_settings(_settings()))

    assert isinstance(result, QueryRejected)
    assert result.rule_id is RuleId.VAL_007
    assert attack not in result.message
    assert "/private/very-secret-path" not in repr(result)


def test_SEC_001_validated_query_contains_normalized_sql_and_ast() -> None:
    """Successful validation returns one normalized statement and its SQLGlot expression."""
    result = validate(" select  1 ; ", SecurityPolicy.from_settings(_settings()))

    assert isinstance(result, ValidatedQuery)
    assert result.sql == "SELECT 1"
    assert type(result.expression).__name__ == "Select"
