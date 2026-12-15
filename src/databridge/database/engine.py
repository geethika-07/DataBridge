"""Async PostgreSQL engine and fail-closed role checks (SEC-003, SEC-004, SEC-005)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from databridge.config import Settings

_MAX_OVERFLOW = 2
_POOL_TIMEOUT_SECONDS = 5
_POOL_RECYCLE_SECONDS = 1800

_ROLE_SAFETY_QUERY = text(
    """
    SELECT
        role.rolsuper AS is_superuser,
        role.rolcreaterole AS can_create_roles,
        role.rolcreatedb AS can_create_databases,
        role.rolbypassrls AS can_bypass_rls,
        current_setting('default_transaction_read_only') = 'on' AS read_only,
        COALESCE((
            SELECT bool_or(has_schema_privilege(current_user, namespace.oid, 'CREATE'))
            FROM pg_namespace AS namespace
        ), false) AS can_create_schema,
        COALESCE((
            SELECT bool_or(
                has_table_privilege(current_user, relation.oid, 'INSERT')
                OR has_table_privilege(current_user, relation.oid, 'UPDATE')
                OR has_table_privilege(current_user, relation.oid, 'DELETE')
                OR has_table_privilege(current_user, relation.oid, 'TRUNCATE')
                OR has_table_privilege(current_user, relation.oid, 'REFERENCES')
                OR has_table_privilege(current_user, relation.oid, 'TRIGGER')
            )
            FROM pg_class AS relation
            JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
            WHERE namespace.nspname = ANY(:allowed_schemas)
              AND relation.relkind IN ('r', 'p', 'v', 'm', 'f')
        ), false) AS can_write_tables,
        pg_has_role(current_user, 'pg_read_server_files', 'MEMBER') AS member_read_files,
        pg_has_role(current_user, 'pg_write_server_files', 'MEMBER') AS member_write_files,
        pg_has_role(current_user, 'pg_execute_server_program', 'MEMBER') AS member_execute_program,
        pg_has_role(current_user, 'pg_monitor', 'MEMBER') AS member_monitor,
        COALESCE((
            SELECT bool_or(pg_has_role(current_user, granted_role.oid, 'MEMBER'))
            FROM pg_roles AS granted_role
            WHERE granted_role.rolname <> current_user
        ), false) AS has_role_membership
    FROM pg_roles AS role
    WHERE role.rolname = current_user
    """
)


class StartupCheckError(RuntimeError):
    """Static startup failure indicating an unsafe or unverifiable role (SEC-003/004)."""


def build_libpq_options(settings: Settings) -> str:
    """Build fixed libpq session options from typed settings (SEC-004, SEC-005)."""
    return (
        "-c default_transaction_read_only=on "
        f"-c statement_timeout={settings.statement_timeout_ms} "
        "-c application_name=databridge"
    )


def create_engine(settings: Settings) -> AsyncEngine:
    """Create a pooled async PostgreSQL engine (SEC-003, SEC-004, SEC-005)."""
    return create_async_engine(
        settings.database_url.get_secret_value(),
        connect_args={"options": build_libpq_options(settings)},
        pool_size=settings.pool_size,
        max_overflow=_MAX_OVERFLOW,
        pool_timeout=_POOL_TIMEOUT_SECONDS,
        pool_pre_ping=True,
        pool_recycle=_POOL_RECYCLE_SECONDS,
    )


async def verify_role_safety(
    connection: AsyncConnection,
    allowed_schemas: Sequence[str],
) -> None:
    """Fail closed unless the active database role satisfies read-only policy (SEC-003/004)."""
    check_failed = False
    status: Any = None
    try:
        result = await connection.execute(
            _ROLE_SAFETY_QUERY,
            {"allowed_schemas": list(allowed_schemas)},
        )
        status = result.mappings().one_or_none()
    except Exception:
        check_failed = True

    if check_failed or status is None:
        raise StartupCheckError("Could not complete PostgreSQL role safety checks.")

    failures = (
        (bool(status["is_superuser"]), "Connected role must not be a superuser."),
        (
            bool(status["can_create_roles"]) or bool(status["can_create_databases"]),
            "Connected role must not have CREATEROLE or CREATEDB privileges.",
        ),
        (bool(status["can_bypass_rls"]), "Connected role must not have BYPASSRLS."),
        (not bool(status["read_only"]), "default_transaction_read_only must be on."),
        (
            bool(status["can_create_schema"]),
            "Connected role must not have CREATE on allowed schemas.",
        ),
        (
            bool(status["can_write_tables"]),
            "Connected role must not have write privileges on allowed tables.",
        ),
        (
            bool(status["member_read_files"])
            or bool(status["member_write_files"])
            or bool(status["member_execute_program"])
            or bool(status["member_monitor"]),
            "Connected role must not belong to privileged PostgreSQL roles.",
        ),
        (
            bool(status["has_role_membership"]),
            "Connected role must not be a member of any other PostgreSQL role.",
        ),
    )
    for failed, message in failures:
        if failed:
            raise StartupCheckError(message)
