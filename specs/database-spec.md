# Database Specification

**Status:** Draft v0.1 | **Requirements:** FR-001-003, FR-009, FR-011, SEC-003, SEC-004, SEC-005, SEC-015

## 1. PostgreSQL setup

- **Version:** PostgreSQL 16 (Docker image `postgres:16`). Versions 14+ are expected to work; CI target is 16.
- **Development database:** `databridge_dev`, seeded with a small realistic schema (e.g. `customers`, `orders`, `order_items`, `products`, `users`) including foreign keys, indexes, check constraints, views and enough rows to exercise pagination and `EXPLAIN` plans. Seed scripts live in `scripts/db/` (created in Phase 1).
- **Init mechanism:** SQL files mounted into `/docker-entrypoint-initdb.d/` run once on first volume creation. Passwords are injected from environment variables, never hardcoded in SQL files committed to the repo.

## 2. Roles and permissions

| Role | Purpose | Used by server? |
|------|---------|-----------------|
| `databridge_admin` | Database owner; runs seed/migrations. | **Never** |
| `databridge_ro` | Runtime role for the MCP server. | Yes |

`databridge_ro` requirements (SEC-003):

- `LOGIN`, `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOREPLICATION`, `NOBYPASSRLS`, with a `CONNECTION LIMIT` matching the pool size plus headroom.
- `GRANT CONNECT` on the database; `GRANT USAGE` on allowed schemas only.
- `GRANT SELECT` on tables/views in allowed schemas, and `ALTER DEFAULT PRIVILEGES ... GRANT SELECT` so new tables are readable. No `INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER`.
- No `CREATE` on any schema; no membership in other roles (in particular none of `pg_read_server_files`, `pg_write_server_files`, `pg_execute_server_program`, `pg_monitor`).
- Role-level defaults: `ALTER ROLE databridge_ro SET default_transaction_read_only = on;` and a role-level `statement_timeout`.
- `REVOKE ALL ON DATABASE ... FROM PUBLIC` then re-grant `CONNECT` explicitly.
- Evaluate (Phase 2) revoking `EXECUTE` on high-risk functions from `PUBLIC` where PostgreSQL permits it; treat as hardening, not as a substitute for validator rules.

Sensitive data: the server exposes whatever `databridge_ro` can `SELECT`. Restricting tables/columns is done with grants (or views), not with application code. This is stated as a limitation in the security spec.

## 3. Read-only access requirements

Two independent mechanisms must both hold (SEC-003, SEC-004):

1. **Privileges:** the role lacks write privileges.
2. **Transaction mode:** every statement runs inside `BEGIN READ ONLY`, set explicitly per transaction even though the role default is also read-only.

A startup self-check (fail closed) verifies: not superuser, not `rolcreaterole`/`rolcreatedb`, `default_transaction_read_only = on`, and no write privilege on a probe of allowed tables (`has_table_privilege`). Failure aborts startup with a clear message.

## 4. Connection management

- SQLAlchemy engine built from `DATABRIDGE_DATABASE_URL` using the `postgresql+psycopg` dialect (psycopg 3).
- Session options passed at connect time via libpq `options`, e.g. `-c default_transaction_read_only=on -c statement_timeout=<ms>`, so they apply even if a code path forgets to set them.
- Per-transaction `SET LOCAL statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout` (values from config; `LOCAL` so they cannot leak across pooled connections).
- `application_name = 'databridge'` for traceability in `pg_stat_activity`.
- Credentials come only from environment variables; the engine's URL is rendered with the password hidden whenever logged or repr'd (NFR-009).

## 5. Transaction management

- One request = one transaction. Always `ROLLBACK` at the end (success or error); `COMMIT` is never issued by the server.
- The validator rejects `BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, `SET`, `RESET`, etc. so user SQL cannot alter transaction state.
- Isolation level: default `READ COMMITTED` initially (open decision whether `REPEATABLE READ` improves pagination consistency; see implementation plan).

## 6. Connection pooling

- SQLAlchemy `QueuePool` equivalent for the async engine: `pool_size = DATABRIDGE_POOL_SIZE` (default 5), small `max_overflow`, `pool_timeout` of a few seconds, `pool_pre_ping = True`, `pool_recycle` set to guard against stale connections.
- Pool exhaustion yields `DATABASE_UNAVAILABLE` with a retry hint rather than blocking indefinitely.
- On return to the pool, connections are rolled back and reset so no session state persists.
- The pool size bounds concurrent database work; combined with timeouts, this bounds resource consumption (NFR-007).

## 7. Schema discovery

- Implemented with SQLAlchemy's `Inspector` APIs (`get_schema_names`, `get_table_names`, `get_view_names`, `get_columns`, `get_pk_constraint`, `get_foreign_keys`, `get_indexes`, `get_unique_constraints`, `get_check_constraints`, `get_table_comment`). Anything the Inspector cannot provide (e.g. approximate row counts) uses fixed, parameterized catalog queries owned by the server.
- Only schemas in `DATABRIDGE_ALLOWED_SCHEMAS` are returned (FR-011). Requests for other schemas return `UNDEFINED_OBJECT`, not "access denied", to avoid leaking schema names.
- Table/schema names supplied by tools are passed to the Inspector as values; they are never concatenated into SQL (SEC-015).
- `get_schema_context` output is compact and deterministic: tables sorted by name, columns in ordinal order, relationships derived from foreign keys. A size budget keeps it within `DATABRIDGE_MAX_RESPONSE_BYTES`; oversized schemas are summarized with a pointer to `describe_table`.
- Results may be cached briefly in memory with explicit invalidation by TTL (open decision; default is no cache in v1).
