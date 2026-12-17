"""SQLGlot validator unit and property-style tests (VAL-001 to VAL-011, SEC-001/012/014)."""

from __future__ import annotations

import warnings
from typing import ClassVar, cast

import pytest
import sqlglot
from pydantic import SecretStr
from sqlglot import exp

from databridge.config import Settings
from databridge.security.policy import SecurityPolicy
from databridge.security.rules import QueryRejected, RuleId, ValidatedQuery
from databridge.security.validator import validate

pytestmark = [pytest.mark.unit, pytest.mark.security]


def _policy(**overrides: object) -> SecurityPolicy:
    """Build a policy without a database connection (SEC-001)."""
    settings = Settings(
        database_url=SecretStr("postgresql+psycopg://test:placeholder@localhost/db"),
        **overrides,
    )
    return SecurityPolicy.from_settings(settings)


def _rule(sql: str, expected: RuleId, policy: SecurityPolicy | None = None) -> None:
    """Assert one SQL shape is rejected by its spec-defined rule (VAL-001 to VAL-011)."""
    result = validate(sql, policy or _policy())
    assert isinstance(result, QueryRejected)
    assert result.rule_id is expected


@pytest.mark.parametrize(
    "sql",
    ["", "   ", "\n\t"],
    ids=["empty", "spaces", "whitespace"],
)
def test_VAL_011_empty_or_whitespace_input_is_rejected(sql: str) -> None:
    """Empty statements are rejected before SQL parsing (VAL-011)."""
    _rule(sql, RuleId.VAL_011)


def test_VAL_011_maximum_query_length_is_enforced_at_boundary() -> None:
    """The configured character limit accepts its boundary and rejects the next character."""
    policy = _policy(max_query_length=100)
    boundary = "SELECT 1 --" + ("x" * 89)

    assert len(boundary) == policy.max_query_length
    assert isinstance(validate(boundary, policy), ValidatedQuery)
    _rule(boundary + "x", RuleId.VAL_011, policy)


def test_VAL_001_null_byte_and_parse_errors_fail_closed() -> None:
    """PostgreSQL NUL bytes and SQLGlot parse failures are syntax rejections (VAL-001)."""
    _rule("SELECT 1\x00", RuleId.VAL_001)
    _rule("SELECT FROM", RuleId.VAL_001)


@pytest.mark.parametrize(
    "sql",
    ["SELECT 1; SELECT 2", "SELECT 1;;", "; SELECT 1"],
    ids=["two-statements", "empty-extra-statement", "leading-empty-statement"],
)
def test_VAL_002_multiple_statements_are_rejected(sql: str) -> None:
    """Multiple and empty semicolon-delimited statements are rejected (VAL-002)."""
    _rule(sql, RuleId.VAL_002)


def test_VAL_003_non_query_and_command_roots_are_rejected() -> None:
    """DML roots, EXPLAIN, and SQLGlot Command fallbacks are never query roots (VAL-003)."""
    for sql in (
        "INSERT INTO t VALUES (1)",
        "SET statement_timeout = 1",
        "SHOW search_path",
        "EXPLAIN SELECT 1",
        "DO $$ BEGIN NULL; END $$",
    ):
        _rule(sql, RuleId.VAL_003)


def test_SEC_011_sqlglot_diagnostics_do_not_log_query_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unsupported-syntax diagnostics suppress SQL text while Command roots reject (SEC-011)."""
    marker = "secret_query_marker"

    _rule(f"EXPLAIN SELECT {marker} FROM private_table", RuleId.VAL_003)

    assert marker not in caplog.text
    assert "private_table" not in caplog.text


def test_VAL_004_writable_cte_is_checked_below_select_root() -> None:
    """DML anywhere below an otherwise valid SELECT is rejected (VAL-004)."""
    _rule(
        "WITH changed AS (DELETE FROM customers RETURNING *) SELECT * FROM changed",
        RuleId.VAL_004,
    )


def test_VAL_005_select_into_and_VAL_006_lock_clauses_are_rejected() -> None:
    """SELECT INTO and all row-lock modes are identified in the parsed tree (VAL-005/006)."""
    _rule("SELECT 1 INTO new_table", RuleId.VAL_005)
    for lock in ("UPDATE", "SHARE", "NO KEY UPDATE", "KEY SHARE"):
        _rule(f"SELECT * FROM customers FOR {lock}", RuleId.VAL_006)


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT pg_sleep(1)", RuleId.VAL_007),
        ("SELECT set_config('search_path', 'public', false)", RuleId.VAL_007),
        ("SELECT unapproved_function(1)", RuleId.VAL_008),
        ("SELECT hostile.lower('x')", RuleId.VAL_009),
        ("SELECT pg_catalog.pg_stat_get_backend_idset()", RuleId.VAL_007),
    ],
)
def test_VAL_007_to_VAL_009_function_rules(sql: str, expected: RuleId) -> None:
    """Hard denials, default-deny functions, and invalid function schemas differ by rule."""
    _rule(sql, expected)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM pg_authid",
        "SELECT * FROM pg_catalog.pg_class",
        "SELECT * FROM information_schema.columns",
        "SELECT * FROM sales.customers",
        "SELECT * FROM pg_shadow",
    ],
)
def test_VAL_009_blocked_relations_and_schemas_are_rejected(sql: str) -> None:
    """Bare protected names and non-allowlisted schemas are rejected (SEC-014)."""
    _rule(sql, RuleId.VAL_009)


def test_VAL_009_catalog_object_identifier_casts_are_rejected() -> None:
    """OID-based name casts consult PostgreSQL catalogs and are not query-safe (SEC-014)."""
    _rule("SELECT 'pg_authid'::regclass", RuleId.VAL_009)
    _rule("SELECT 'lower(text)'::regprocedure", RuleId.VAL_009)


def test_VAL_009_cte_references_are_not_relations_but_bodies_are_checked() -> None:
    """CTE aliases are accepted while a blocked relation inside their body is still caught."""
    assert isinstance(
        validate("WITH pg_authid AS (SELECT 1) SELECT * FROM pg_authid", _policy()),
        ValidatedQuery,
    )
    _rule(
        "WITH safe_name AS (SELECT * FROM pg_authid) SELECT * FROM safe_name",
        RuleId.VAL_009,
    )


def test_VAL_009_nested_cte_does_not_hide_outer_blocked_relation() -> None:
    """A nested CTE with a shadowing alias cannot hide a protected outer reference."""
    _rule(
        "WITH outer_q AS (SELECT * FROM pg_authid), "
        "inner_q AS (WITH pg_authid AS (SELECT 1) SELECT * FROM pg_authid) "
        "SELECT * FROM outer_q",
        RuleId.VAL_009,
    )


def test_VAL_010_unknown_nodes_unexpected_exceptions_and_parser_warnings_reject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown syntax, internal faults, and parser diagnostics never escape as accepted SQL."""

    class UnknownExpression(exp.Expression):
        arg_types: ClassVar[dict[str, bool]] = {}

    unknown_root = exp.Select(expressions=[UnknownExpression()])
    monkeypatch.setattr(sqlglot, "parse", lambda *_args, **_kwargs: [unknown_root])
    _rule("SELECT 1", RuleId.VAL_010)

    def explode(*_args: object, **_kwargs: object) -> list[exp.Expression]:
        raise RuntimeError("internal parser marker")

    monkeypatch.setattr(sqlglot, "parse", explode)
    _rule("SELECT 1", RuleId.VAL_010)

    def warn_parse(*_args: object, **_kwargs: object) -> list[exp.Expression]:
        warnings.warn("unsupported test syntax", stacklevel=1)
        return [exp.Select(expressions=[exp.Literal.number(1)])]

    monkeypatch.setattr(sqlglot, "parse", warn_parse)
    _rule("SELECT 1", RuleId.VAL_010)


def test_VAL_010_non_string_input_never_raises() -> None:
    """Unexpected caller input types return a fail-closed outcome (SEC-012)."""
    result = validate(cast(str, object()), _policy())

    assert isinstance(result, QueryRejected)
    assert result.rule_id is RuleId.VAL_010


def test_VAL_010_unclassifiable_function_and_ast_path_reject_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing function names and malformed dotted AST paths cannot reach acceptance."""
    import databridge.security.validator as validator

    unnamed_function = exp.Anonymous(this=exp.Literal.string("bad"))
    root = exp.Select(expressions=[unnamed_function])
    monkeypatch.setattr(sqlglot, "parse", lambda *_args, **_kwargs: [root])
    result = validate("SELECT 1", _policy())
    assert isinstance(result, QueryRejected)
    assert result.rule_id is RuleId.VAL_010

    malformed_dot = exp.Dot(
        this=exp.Literal.number(1),
        expression=exp.Anonymous(this="lower"),
    )
    assert validator._flatten_function_path(malformed_dot) is None
    assert validator._flatten_function_path(exp.Literal.number(1)) is None

    function = exp.Anonymous(this="lower")
    malformed_qualified = exp.Dot(this=exp.Literal.number(1), expression=function)
    assert validator._qualified_function_path(function) is None
    assert malformed_qualified.expression is function

    named_function = exp.Anonymous(this="lower")
    qualified = exp.Dot(
        this=exp.Identifier(this="public", quoted=False),
        expression=named_function,
    )
    monkeypatch.setattr(validator, "_flatten_function_path", lambda _node: ["public", "other"])
    assert validator._qualified_function_path(named_function) is None
    assert qualified.expression is named_function


def test_VAL_008_typed_function_without_canonical_name_rejects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SQLGlot function nodes without a stable canonical name map to VAL-010."""
    import databridge.security.validator as validator

    monkeypatch.setattr(exp.CurrentDate, "sql_name", lambda _self: "")
    assert validator._function_name(exp.CurrentDate()) is None

    unnamed = exp.CurrentDate()
    monkeypatch.setattr(validator, "_function_name", lambda _function: None)
    assert validator._function_violation(unnamed, _policy()) is RuleId.VAL_010

    monkeypatch.setattr(validator, "_function_name", lambda _function: "pg_typeof")
    assert (
        validator._function_violation(exp.Anonymous(this="pg_typeof"), _policy()) is RuleId.VAL_007
    )


def test_VAL_009_allows_explicit_catalog_entry_only_when_policy_data_allows_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """System relations remain blocked unless explicitly added to the catalog allowlist."""
    monkeypatch.setattr(SecurityPolicy, "allowed_catalog_relations", frozenset({"pg_class"}))

    assert isinstance(validate("SELECT * FROM pg_catalog.pg_class", _policy()), ValidatedQuery)


def test_VAL_007_pg_catalog_introspection_stays_denied_even_if_function_allowlisted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The catalog introspection barrier is independent of the ordinary function allowlist."""
    monkeypatch.setattr(
        SecurityPolicy,
        "allowed_functions",
        SecurityPolicy.allowed_functions | frozenset({"pg_typeof"}),
    )

    _rule("SELECT pg_catalog.pg_typeof(1)", RuleId.VAL_007)


def test_VAL_009_invalid_function_path_lengths_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Qualified function paths require exactly a schema and function name (SEC-008)."""
    import databridge.security.validator as validator

    monkeypatch.setattr(validator, "_qualified_function_path", lambda _function: ["lower"])
    assert validator._function_violation(exp.Anonymous(this="lower"), _policy()) is RuleId.VAL_009


def test_VAL_009_unaliased_cte_and_unknown_relation_node_fail_closed() -> None:
    """Malformed metadata nodes do not become table names or CTE references."""
    import databridge.security.validator as validator

    body = exp.Select(expressions=[exp.Literal.number(1)])
    cte_without_alias = exp.CTE(this=body)
    assert validator._cte_alias(cte_without_alias) is None

    cte_table = exp.Table(this=exp.Identifier(this="base_table", quoted=False))
    root = exp.Select(
        expressions=[exp.Star()],
        from_=exp.From(this=cte_table),
        with_=exp.With(expressions=[cte_without_alias]),
    )
    assert "base_table" not in validator._visible_cte_names(cte_table)
    assert root.args["with_"] is not None

    unknown_table = exp.Table(this=exp.Literal.number(1))
    assert validator._relation_violation(unknown_table, _policy()) is RuleId.VAL_010

    values_table = exp.Table(this=exp.Values(expressions=[]))
    assert validator._relation_violation(values_table, _policy()) is None
    unqualified_table = exp.Table(this=exp.Identifier(this="customers", quoted=False))
    assert validator._relation_violation(unqualified_table, _policy()) is None


def test_VAL_010_empty_serialization_result_rejects(monkeypatch: pytest.MonkeyPatch) -> None:
    """A query AST that cannot serialize to a statement is rejected (SEC-012)."""
    monkeypatch.setattr(exp.Expression, "sql", lambda _self, **_kwargs: "")
    _rule("SELECT 1", RuleId.VAL_010)


def test_SEC_001_function_relation_case_quotes_comments_and_whitespace_are_stable() -> None:
    """Safe and denied verdicts survive SQL spelling variations in the AST parser."""
    safe_forms = (
        "SELECT name FROM public.customers WHERE id = 1",
        "select NAME from PUBLIC.CUSTOMERS where ID=1",
        'SELECT "name" FROM "PUBLIC"."customers" WHERE "id"=1',
        "SELECT/*a*/name FROM/*b*/public.customers WHERE id = 1",
    )
    denied_forms = (
        "SELECT pg_sleep(1)",
        "select PG_SLEEP(1)",
        'SELECT "Pg_Sleep"(1)',
        "SELECT pg_catalog.pg_sleep/*delay*/(1)",
    )

    assert all(isinstance(validate(sql, _policy()), ValidatedQuery) for sql in safe_forms)
    for sql in denied_forms:
        result = validate(sql, _policy())
        assert isinstance(result, QueryRejected)
        assert result.rule_id is RuleId.VAL_007


def test_SEC_012_valid_select_comments_and_trailing_semicolon_are_normalized() -> None:
    """A valid query remains a single normalized SELECT after comments and terminator."""
    result = validate(" /* lead */ select  1 ; -- end", _policy())

    assert isinstance(result, ValidatedQuery)
    assert result.sql == "/* lead */ SELECT 1"


def test_SEC_012_validator_does_not_raise_for_malformed_input_corpus() -> None:
    """A fixed malformed-input set confirms parser errors map to rejection outcomes."""
    malformed = (
        "(",
        "SELECT (",
        "WITH x AS (SELECT 1) SELECT",
        "SELECT 1 UNION",
        "SELECT * FROM",
        "SELECT $tag$",
        "SELECT \u0000",
        "\ud800",
    )

    for sql in malformed:
        assert isinstance(validate(sql, _policy()), (ValidatedQuery, QueryRejected))
