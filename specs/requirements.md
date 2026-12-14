# Requirements Specification

**Status:** Draft v0.1 | **Owner:** Project author | **Related:** [architecture](architecture.md), [security-spec](security-spec.md), [mcp-tools-spec](mcp-tools-spec.md), [testing-spec](testing-spec.md)

Every requirement has a stable ID. Code comments, tests and plans reference these IDs for traceability. IDs are never reused; retired requirements are marked `Withdrawn`.

## 1. Objectives

| ID | Objective |
|----|-----------|
| O-1 | Let an MCP client (e.g. Claude Desktop) explore and query a PostgreSQL database through well-defined tools. |
| O-2 | Make AI-driven database access safe by default: read-only, bounded, validated and auditable. |
| O-3 | Give the AI accurate context (schema, relationships, structured errors, query plans) so it can reason about SQL without DataBridge embedding any LLM. |
| O-4 | Be reproducible, tested and explainable: a reviewer can clone, run one Compose command, and verify the security claims via the test suite. |

## 2. Problem statement

AI assistants cannot inspect a local database on their own. Giving them a raw connection is dangerous: generated SQL can modify data, run for minutes, or return so many rows that it floods the model's context window. DataBridge sits between the assistant and PostgreSQL, exposing a small set of structured MCP tools and enforcing security and resource limits on every request.

## 3. Target users

- **Developers** exploring or debugging a local or staging PostgreSQL database with an AI assistant.
- **Analysts** asking natural-language questions against a database they may only read.
- **Reviewers/interviewers** evaluating the project's engineering quality (secondary audience; drives the documentation and test requirements).

Not a target: production multi-tenant deployments, untrusted end users (see section 7).

## 4. Functional requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-001 | `list_tables` returns the tables (and views) visible in allowed schemas. | Must |
| FR-002 | `describe_table` returns columns, types, nullability, defaults, primary key, foreign keys, unique/check constraints and indexes for one table. | Must |
| FR-003 | `get_schema_context` returns a compact, structured overview of all allowed tables, columns and foreign-key relationships suitable for LLM prompting. | Must |
| FR-004 | `execute_query` executes a single validated read-only SQL statement and returns structured results. | Must |
| FR-005 | Results are paginated with configurable page size, a hard maximum page size, and a response-size cap; truncation is always reported explicitly. | Must |
| FR-006 | Failures return a structured error with category, database message, SQLSTATE (if any), relevant schema context and a correction hint where available. | Must |
| FR-007 | `explain_query` returns the PostgreSQL execution plan for a validated query without executing it. | Must |
| FR-008 | Every `execute_query` and `explain_query` attempt (success, failure, rejection) is written to an audit log with query text, duration, row count and status. | Must |
| FR-009 | All settings (database URL, schemas, timeouts, limits, log paths) come from environment variables with documented defaults; no secrets in code. | Must |
| FR-010 | The server uses the MCP stdio transport and works with Claude Desktop. | Must |
| FR-011 | Only schemas listed in `DATABRIDGE_ALLOWED_SCHEMAS` are visible through schema tools and queryable through `execute_query`. | Should |

## 5. Non-functional requirements

| ID | Requirement | Measure |
|----|-------------|---------|
| NFR-001 | Python 3.12+, fully type-hinted, passes `mypy --strict` on `src/`. | CI/local check |
| NFR-002 | Validation overhead is small relative to query time. | p95 validation < 50 ms for queries under 10 KB |
| NFR-003 | Tool output is deterministic and machine-parseable (stable field names, stable ordering of metadata). | Snapshot tests |
| NFR-004 | One-command reproducible environment from a clean clone. | Documented Compose flow, AC-009 |
| NFR-005 | Test coverage: security package >= 95% line+branch; overall >= 85%. | `pytest --cov` |
| NFR-006 | stdout is reserved for MCP protocol traffic; all logs go to stderr or files. | MCP protocol test |
| NFR-007 | Server memory use is bounded regardless of result-set size. | Large-result integration test |
| NFR-008 | `ruff check` and `ruff format --check` pass; modules have single clear responsibilities. | Local check |
| NFR-009 | Errors never leak credentials, connection strings or stack traces to the client. | Error-response tests |

## 6. Security requirements

Detailed in [security-spec.md](security-spec.md). Summary of the requirement IDs:

| ID | Requirement |
|----|-------------|
| SEC-001 | Every query is parsed with SQLGlot and validated structurally on the AST, never by keyword matching alone. |
| SEC-002 | Exactly one statement per request; multi-statement input is rejected. |
| SEC-003 | The server connects as a least-privilege, read-only PostgreSQL role. |
| SEC-004 | Every query runs inside a `READ ONLY` transaction that is always rolled back. |
| SEC-005 | Statement, lock and idle-in-transaction timeouts are enforced server-side in PostgreSQL. |
| SEC-006 | Rows returned are capped per page and per request. |
| SEC-007 | Serialized responses are capped in bytes. |
| SEC-008 | Function calls are controlled by an allowlist plus a non-overridable denylist of dangerous functions. |
| SEC-009 | Writable CTEs, `SELECT INTO`, `COPY`, locking clauses, session/transaction control and other unsafe constructs are rejected. |
| SEC-010 | `explain_query` never uses `ANALYZE` and validates the inner statement first. |
| SEC-011 | Secrets are loaded from the environment, never logged, never committed. |
| SEC-012 | The validator fails closed: unknown or unsupported syntax is rejected. |
| SEC-013 | Rejected queries are audited like executed ones. |
| SEC-014 | Access to sensitive system catalogs and schemas is blocked. |
| SEC-015 | Identifiers supplied to metadata tools are never string-interpolated into SQL. |

## 7. Constraints and out-of-scope

**Constraints**
- PostgreSQL only (target 16; 14+ expected to work).
- Python 3.12+, stack as listed in `pyproject.toml`.
- Single-user, local-trust model: the MCP client and the human behind it are trusted to hold the database credentials, but *the model's generated SQL is not trusted*.

**Out of scope (v1)**
- Write operations (INSERT/UPDATE/DELETE/DDL) of any kind.
- Other database engines; HTTP/SSE transports; authentication of multiple users.
- Frontend, dashboards, charts, analytics, ML, or any embedded LLM.
- Row-level or column-level masking (use PostgreSQL grants on the read-only role instead).
- Query result caching, query rewriting/optimization.

## 8. Acceptance criteria (project level)

| ID | Criterion | Covers |
|----|-----------|--------|
| AC-001 | Claude Desktop launches the server over stdio, completes the MCP handshake and lists all five tools. | FR-010, NFR-006 |
| AC-002 | On the seeded database, `list_tables`, `describe_table` and `get_schema_context` return correct, complete metadata. | FR-001-003, FR-011 |
| AC-003 | `execute_query` returns correct rows; pagination, page-size cap and response-size cap behave as specified. | FR-004, FR-005, SEC-006/007 |
| AC-004 | Every case in the attack corpus is rejected and the database is verified unchanged afterward. | SEC-001/002/008/009/014 |
| AC-005 | With the AST validator deliberately bypassed in a test harness, write attempts still fail at the database layer. | SEC-003, SEC-004 |
| AC-006 | A long-running allowed query is cancelled by `statement_timeout` within the configured limit plus tolerance. | SEC-005 |
| AC-007 | `explain_query` returns a plan and does not execute the statement. | FR-007, SEC-010 |
| AC-008 | The audit log contains entries for successful, failed and rejected requests with all required fields. | FR-008, SEC-013 |
| AC-009 | From a clean clone, the documented Compose steps produce a working environment. | NFR-004 |
| AC-010 | README and design documentation explain architecture, security layers, limitations and trade-offs. | O-4 |
