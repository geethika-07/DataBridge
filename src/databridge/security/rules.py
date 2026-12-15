"""Static SQL validation outcomes and rule IDs (SEC-001, SEC-009, SEC-012)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from sqlglot import exp


class RuleId(StrEnum):
    """Stable validation rules defined by security-spec section 3.3 (VAL-001 to VAL-012)."""

    VAL_001 = "VAL-001"
    VAL_002 = "VAL-002"
    VAL_003 = "VAL-003"
    VAL_004 = "VAL-004"
    VAL_005 = "VAL-005"
    VAL_006 = "VAL-006"
    VAL_007 = "VAL-007"
    VAL_008 = "VAL-008"
    VAL_009 = "VAL-009"
    VAL_010 = "VAL-010"
    VAL_011 = "VAL-011"
    VAL_012 = "VAL-012"


_MESSAGES: dict[RuleId, str] = {
    RuleId.VAL_001: "SQL could not be parsed as PostgreSQL syntax.",
    RuleId.VAL_002: "Exactly one SQL statement is allowed.",
    RuleId.VAL_003: "Only a single SELECT query or set operation is allowed.",
    RuleId.VAL_004: "Data-changing statements are not allowed anywhere in a query.",
    RuleId.VAL_005: "SELECT INTO is not allowed.",
    RuleId.VAL_006: "Row-locking clauses are not allowed.",
    RuleId.VAL_007: "The query uses a prohibited PostgreSQL function.",
    RuleId.VAL_008: "The query uses a function outside the approved allowlist.",
    RuleId.VAL_009: "The query references a relation or schema outside the allowed set.",
    RuleId.VAL_010: "The query contains syntax that DataBridge cannot classify safely.",
    RuleId.VAL_011: "The query is empty or exceeds the configured length limit.",
    RuleId.VAL_012: "The requested EXPLAIN options are not allowed.",
}


@dataclass(frozen=True, slots=True)
class QueryRejected:
    """A static, non-echoing validation rejection (SEC-011, SEC-012, NFR-009)."""

    rule_id: RuleId

    @property
    def message(self) -> str:
        """Return the static user-safe message for this rule (NFR-009)."""
        return _MESSAGES[self.rule_id]


@dataclass(frozen=True, slots=True)
class ValidatedQuery:
    """A normalized single PostgreSQL statement and its parsed AST (SEC-001, SEC-002)."""

    sql: str
    expression: exp.Expression
