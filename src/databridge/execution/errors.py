"""Map PostgreSQL SQLSTATEs to safe public error envelopes (FR-006, NFR-009)."""

from __future__ import annotations

import re
from collections.abc import Iterator

from sqlalchemy.exc import InterfaceError as SQLAlchemyInterfaceError
from sqlalchemy.exc import OperationalError as SQLAlchemyOperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from databridge.schemas.errors import ErrorCategory, ErrorDetails, ErrorEnvelope

_SAFE_MESSAGES = {
    ErrorCategory.SYNTAX_ERROR: "PostgreSQL could not parse the query.",
    ErrorCategory.UNDEFINED_OBJECT: "The query references an unavailable database object.",
    ErrorCategory.PERMISSION_DENIED: "The database denied this operation.",
    ErrorCategory.TIMEOUT: "The query exceeded a database timeout.",
    ErrorCategory.DATA_ERROR: "The query has a data or type error.",
    ErrorCategory.DATABASE_UNAVAILABLE: "The database is temporarily unavailable.",
    ErrorCategory.INTERNAL_ERROR: "An unexpected server error occurred.",
}


def _exception_chain(error: BaseException) -> Iterator[BaseException]:
    """Walk wrapped driver exceptions without rendering their potentially sensitive text."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        nested = getattr(current, "orig", None)
        if not isinstance(nested, BaseException):
            nested = current.__cause__
        current = nested if isinstance(nested, BaseException) else None


def sqlstate_from_exception(error: BaseException) -> str | None:
    """Extract psycopg's SQLSTATE from SQLAlchemy wrappers (FR-006)."""
    for current in _exception_chain(error):
        code = getattr(current, "sqlstate", None)
        if isinstance(code, str) and len(code) == 5:
            return code
        diagnostic = getattr(current, "diag", None)
        code = getattr(diagnostic, "sqlstate", None)
        if isinstance(code, str) and len(code) == 5:
            return code
    return None


def category_for_sqlstate(sqlstate: str | None) -> ErrorCategory:
    """Apply the SQLSTATE category mapping from mcp-tools-spec section 7."""
    if sqlstate == "42601":
        return ErrorCategory.SYNTAX_ERROR
    if sqlstate in {"42P01", "42703", "42883", "3F000"}:
        return ErrorCategory.UNDEFINED_OBJECT
    if sqlstate in {"42501", "25006"}:
        return ErrorCategory.PERMISSION_DENIED
    if sqlstate in {"57014", "55P03"}:
        return ErrorCategory.TIMEOUT
    if sqlstate is not None and (sqlstate.startswith("22") or sqlstate in {"42804", "42846"}):
        return ErrorCategory.DATA_ERROR
    if sqlstate is not None and (
        sqlstate.startswith("08") or sqlstate.startswith("53") or sqlstate.startswith("57P")
    ):
        return ErrorCategory.DATABASE_UNAVAILABLE
    return ErrorCategory.INTERNAL_ERROR


def map_database_error(error: BaseException) -> ErrorEnvelope:
    """Return a safe envelope with SQLSTATE; never expose driver text or internals (NFR-009)."""
    sqlstate = sqlstate_from_exception(error)
    unavailable = isinstance(
        error,
        (PoolTimeoutError, SQLAlchemyInterfaceError, SQLAlchemyOperationalError),
    )
    if not unavailable:
        unavailable = any(
            isinstance(
                current,
                (SQLAlchemyInterfaceError, SQLAlchemyOperationalError),
            )
            for current in _exception_chain(error)
        )
    category = (
        category_for_sqlstate(sqlstate)
        if sqlstate is not None
        else ErrorCategory.DATABASE_UNAVAILABLE
        if unavailable
        else ErrorCategory.INTERNAL_ERROR
    )
    message = _SAFE_MESSAGES[category]
    if sqlstate == "25006":
        message = "PostgreSQL rejected the operation because the transaction is read only."
    details = ErrorDetails(category=category, message=message, sqlstate=sqlstate)
    if category is ErrorCategory.UNDEFINED_OBJECT:
        primary = next(
            (
                getattr(getattr(item, "diag", None), "message_primary", "")
                for item in _exception_chain(error)
                if getattr(getattr(item, "diag", None), "message_primary", None)
            ),
            "",
        )
        missing = re.search(r'(?:column|relation) "([^"]+)" does not exist', primary)
        if missing:
            details.context = {"object_type": "column" if "column" in primary else "table"}
            details.hint = f"Check the name {missing.group(1)!r} against allowed schema metadata."
    return ErrorEnvelope(error=details)
