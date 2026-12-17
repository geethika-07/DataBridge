"""Fail-closed PostgreSQL AST validation (SEC-001, SEC-002, SEC-008, SEC-009, SEC-012, SEC-014)."""

from __future__ import annotations

import warnings
from collections.abc import Iterable
from typing import cast

import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel, ParseError

from databridge.security.policy import SecurityPolicy
from databridge.security.rules import QueryRejected, RuleId, ValidatedQuery


def _reject(rule_id: RuleId) -> QueryRejected:
    """Build a static rejection without retaining attacker-controlled SQL (SEC-011)."""
    return QueryRejected(rule_id)


def _normalized_identifier(value: exp.Expression | str | None) -> str | None:
    """Return an identifier's case-folded name regardless of SQL quoting (SEC-014)."""
    if isinstance(value, exp.Identifier):
        raw = value.this
    elif isinstance(value, str):
        raw = value
    else:
        return None
    return raw.casefold() if isinstance(raw, str) else None


def _function_name(function: exp.Func) -> str | None:
    """Normalize Anonymous source names and typed SQLGlot function names (SEC-008)."""
    if isinstance(function, exp.Anonymous):
        return _normalized_identifier(function.this)
    name = function.sql_name()
    if not isinstance(name, str) or not name:
        return None
    return name.casefold()


def _flatten_function_path(node: exp.Expression) -> list[str] | None:
    """Read only a dotted function call path; non-identifier paths fail closed (SEC-008)."""
    if isinstance(node, exp.Identifier):
        name = _normalized_identifier(node)
        return [name] if name is not None else None
    if isinstance(node, exp.Anonymous):
        name = _function_name(node)
        return [name] if name is not None else None
    if isinstance(node, exp.Func):
        name = _function_name(node)
        return [name] if name is not None else None
    if isinstance(node, exp.Dot):
        left = _flatten_function_path(node.this)
        right = _flatten_function_path(node.expression)
        if left is None or right is None:
            return None
        return [*left, *right]
    return None


def _qualified_function_path(function: exp.Func) -> list[str] | None:
    """Return a schema-qualified function path when SQLGlot wrapped it in Dot nodes."""
    parent = function.parent
    if not isinstance(parent, exp.Dot) or parent.expression is not function:
        return None

    path = _flatten_function_path(parent)
    if path is None or not path or path[-1] != _function_name(function):
        return None
    return path


def _is_hard_denied(name: str, policy: SecurityPolicy) -> bool:
    """Check exact and family-wide hard denials that policy cannot override (SEC-008)."""
    return name in policy.hard_denied_functions or any(
        name.startswith(prefix) for prefix in policy.hard_denied_function_prefixes
    )


def _function_violation(function: exp.Func, policy: SecurityPolicy) -> RuleId | None:
    """Return the applicable function policy rule, if a call is prohibited (SEC-008)."""
    name = _function_name(function)
    if name is None:
        return RuleId.VAL_010
    if _is_hard_denied(name, policy):
        return RuleId.VAL_007

    path = _qualified_function_path(function)
    schema: str | None = None
    if path is not None:
        if len(path) != 2:
            return RuleId.VAL_009
        schema = path[0]
        if schema != "pg_catalog" and schema not in policy.allowed_schemas:
            return RuleId.VAL_009

    # Catalog internals resolve through PostgreSQL's implicit search path too.
    if name.startswith("pg_") and name not in policy.allowed_functions:
        return RuleId.VAL_007
    if schema == "pg_catalog" and name.startswith("pg_"):
        return RuleId.VAL_007
    if name not in policy.allowed_functions:
        return RuleId.VAL_008
    return None


def _is_descendant(node: exp.Expression, ancestor: exp.Expression) -> bool:
    """Return whether an AST node is nested below a candidate CTE definition."""
    current = node.parent
    while current is not None:
        if current is ancestor:
            return True
        current = current.parent
    return False


def _cte_alias(cte: exp.Expression) -> str | None:
    """Extract a CTE alias from the SQLGlot TableAlias representation."""
    alias = cte.args.get("alias")
    if isinstance(alias, exp.TableAlias):
        return _normalized_identifier(alias.this)
    return None


def _visible_cte_names(table: exp.Table) -> frozenset[str]:
    """Resolve lexical CTE names without treating a nonrecursive CTE as its own source."""
    names: set[str] = set()
    current = table.parent
    while current is not None:
        if isinstance(current, (exp.Select, exp.SetOperation)):
            with_clause = current.args.get("with_")
            if isinstance(with_clause, exp.With):
                ctes = [item for item in with_clause.expressions if isinstance(item, exp.CTE)]
                containing = next((item for item in ctes if _is_descendant(table, item)), None)
                recursive = bool(with_clause.args.get("recursive"))
                visible: Iterable[exp.CTE] = ctes
                if containing is not None and not recursive:
                    containing_index = ctes.index(containing)
                    visible = ctes[:containing_index]
                for cte in visible:
                    alias = _cte_alias(cte)
                    if alias is not None:
                        names.add(alias)
        current = current.parent
    return frozenset(names)


def _relation_violation(table: exp.Table, policy: SecurityPolicy) -> RuleId | None:
    """Enforce blocked names and the configured schema allowlist (SEC-014)."""
    if isinstance(table.this, exp.Func):
        return None
    relation = _normalized_identifier(table.this)
    if relation is None:
        if isinstance(table.this, (exp.Values, exp.Subquery)):
            return None
        return RuleId.VAL_010

    schema = _normalized_identifier(table.args.get("db"))
    catalog = _normalized_identifier(table.args.get("catalog"))
    if catalog is not None:
        return RuleId.VAL_009

    if schema is None and relation in _visible_cte_names(table):
        return None
    if relation in policy.blocked_relations:
        return RuleId.VAL_009
    if schema is None and relation.startswith("pg_"):
        return RuleId.VAL_009
    if schema is not None:
        if schema in {"pg_catalog", "information_schema"}:
            if relation not in policy.allowed_catalog_relations:
                return RuleId.VAL_009
        elif schema not in policy.allowed_schemas:
            return RuleId.VAL_009
    return None


def _validate_tree(root: exp.Expression, policy: SecurityPolicy) -> RuleId | None:
    """Apply whole-tree checks for structural and policy rules VAL-004 to VAL-010."""
    nodes = list(root.walk())
    if any(type(node).__name__ in policy.dml_ddl_node_types for node in nodes):
        return RuleId.VAL_004

    for node in nodes:
        if isinstance(node, exp.Select) and node.args.get("into") is not None:
            return RuleId.VAL_005
    if any(type(node).__name__ == "Lock" for node in nodes):
        return RuleId.VAL_006

    for node in nodes:
        if isinstance(node, exp.Func):
            violation = _function_violation(node, policy)
            if violation is not None:
                return violation
        if isinstance(node, exp.Table):
            violation = _relation_violation(node, policy)
            if violation is not None:
                return violation
        node_type = type(node).__name__
        if node_type == "ObjectIdentifier":
            return RuleId.VAL_009
        if node_type not in policy.node_type_allowlist:
            return RuleId.VAL_010
    return None


def _validate_parsed(sql: str, policy: SecurityPolicy) -> ValidatedQuery | QueryRejected:
    """Validate parser results; separated to make unexpected failures fail closed (SEC-012)."""
    with warnings.catch_warnings(record=True) as parser_warnings:
        warnings.simplefilter("always")
        parsed = sqlglot.parse(
            sql,
            read="postgres",
            error_level=ErrorLevel.RAISE,
            error_message_context=0,
        )

    statements = [
        expression
        for expression in parsed
        if expression is not None and type(expression).__name__ != "Semicolon"
    ]
    if any(expression is None for expression in parsed) or len(statements) != 1:
        return _reject(RuleId.VAL_002)

    root = cast(exp.Expression, statements[0])
    if type(root).__name__ not in policy.query_root_types:
        return _reject(RuleId.VAL_003)
    if parser_warnings:
        return _reject(RuleId.VAL_010)

    violation = _validate_tree(root, policy)
    if violation is not None:
        return _reject(violation)

    normalized_sql = root.sql(dialect="postgres", pretty=False)
    if not normalized_sql.strip():
        return _reject(RuleId.VAL_010)
    return ValidatedQuery(sql=normalized_sql, expression=root)


def validate(sql: str, policy: SecurityPolicy) -> ValidatedQuery | QueryRejected:
    """Validate exactly one read-only PostgreSQL query with fail-closed AST checks (SEC-001/012)."""
    try:
        if not isinstance(sql, str):
            return _reject(RuleId.VAL_010)
        if len(sql) > policy.max_query_length or not sql.strip():
            return _reject(RuleId.VAL_011)
        if "\x00" in sql:
            return _reject(RuleId.VAL_001)
        return _validate_parsed(sql, policy)
    except ParseError:
        return _reject(RuleId.VAL_001)
    except Exception:
        return _reject(RuleId.VAL_010)
