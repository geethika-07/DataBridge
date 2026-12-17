# Tooling verification and decisions

**Task:** T1.1 Tooling verification  
**Requirements in context:** NFR-001, NFR-008, FR-010, SEC-001, SEC-002, SEC-009, SEC-012

This record reflects the verified T1.1 environment. The editable install completed successfully after pip was allowed network access. Versions below are the exact `pip list` output for the direct dependencies and development tools requested by T1.1.

## Environment

The local environment uses Windows with Python 3.13.1. The Docker image uses Python 3.12. CI is planned for both Python versions in Phase 4.

| Package | Installed version |
|---|---:|
| mcp | 1.30.0 |
| SQLAlchemy | 2.0.59 |
| psycopg | 3.3.10 |
| sqlglot | 30.40.0 |
| pydantic | 2.14.4 |
| pydantic-settings | 2.16.4 |
| pytest | 9.2.0 |
| pytest-asyncio | 1.5.0 |
| pytest-cov | 7.1.0 |
| ruff | 0.17.7 |
| mypy | 2.4.1 |

The declared dependency ranges installed successfully on Python 3.13, so no range correction was indicated by this verification. SQLGlot is now pinned exactly in `pyproject.toml` because its security-sensitive AST behavior must be reproducible.

## Installed API findings

### MCP SDK 1.30.0

Inspection was against the installed `mcp.server.fastmcp.server`, `mcp.server.lowlevel.server`, `mcp.server.stdio`, and `mcp.types` modules.

- The high-level path is `FastMCP(name=...)`, `@server.tool(name=..., description=..., annotations=..., structured_output=...)`, and `server.run(transport="stdio")` (or `await server.run_stdio_async()`). The decorator source passes the description, annotations and structured-output option to registration.
- `ToolAnnotations` supports `readOnlyHint`, `destructiveHint`, `idempotentHint`, and `openWorldHint`.
- In the low-level API, `Server(name=...)` registers list/call handlers via `@server.list_tools()` and `@server.call_tool()`. `mcp.server.stdio.stdio_server()` supplies stdin/stdout streams for `Server.run(...)`. The call handler may return `CallToolResult(content=..., structuredContent=..., isError=...)` directly.
- The low-level handler implementation explicitly accepts a `dict` as structured output, mirrors that object as JSON text content, and sets `isError=False`. It returns an explicitly supplied `CallToolResult` as-is. Exceptions in the handler become error results through `_make_error_result`; inspect that helper before relying on its exact serialization.
- The FastMCP registration API includes `structured_output`. The SDK also provides `ToolError` for tool failures; its exact payload representation should be exercised in a protocol test before adopting it for the spec's requirement that the JSON error body accompany `isError=true`.
- Trade-off: FastMCP is a compact registration and stdio path with declarative descriptions, annotations and structured-output support. Low-level `Server` exposes `CallToolResult` fields directly and offers more control over the exact content/error response, at the cost of manual registration and protocol plumbing. Both shapes exist in the installed SDK.

### SQLAlchemy 2.0.59 and psycopg 3.3.10

- `sqlalchemy.ext.asyncio.create_async_engine(url, **kw)` accepted `postgresql+psycopg://user:pass@localhost/db` and constructed an `AsyncEngine` without opening a database connection. The constructor accepted `connect_args={"options": "-c default_transaction_read_only=on"}`, `pool_size`, `max_overflow`, `pool_timeout`, and `pool_recycle`.
- `AsyncConnection.run_sync(fn, *arg, **kw)` exists. The supported inspection pattern is `await async_connection.run_sync(lambda sync_connection: sqlalchemy.inspect(sync_connection))`; pass that synchronous connection to `inspect()` and use the returned Inspector inside the callback. This task did not connect to a database or call Inspector methods against a live database.
- The dialect and async engine are provided by the installed SQLAlchemy psycopg dialect and psycopg 3 package. Engine construction was verified; a network/database connection was not attempted.

### SQLGlot 30.40.0, PostgreSQL dialect

`sqlglot.parse(sql, read="postgres")` returned these roots (each entry below is the expression class and canonical SQL rendering). A writable CTE remains rooted at `Select`, so a validator must inspect descendants, not only the root.

| Input shape | Root expression and representation |
|---|---|
| `SELECT 1` | `Select`; renders `SELECT 1` |
| `WITH x AS (DELETE FROM t RETURNING *) SELECT * FROM x` | `Select`; the `With` is attached to the select tree and the CTE body contains a `Delete` node |
| `SELECT 1 INTO x` | `Select`; `INTO` is represented on the `Select` expression |
| `INSERT INTO t VALUES (1)` | `Insert` |
| `COPY t TO STDOUT` | `Copy` |
| `SET statement_timeout = 1` | `Set` |
| `EXPLAIN SELECT 1` | `Command`; parser emitted an unsupported-syntax warning and fell back to `Command` |
| `SELECT 1; SELECT 2` | two `Select` expressions in the returned list |

These observations support checking parse-list length, query root type, the full AST for DML/DDL nodes, and the `Select` `into` argument. The warning and fallback for EXPLAIN reinforce rejecting it as an unsupported/non-query root. Parser behavior is version-sensitive; validator tests must pin and cover the chosen SQLGlot release.

**T2.1–T2.3 SQLGlot probes (30.40.0):** the implementation relies on the observed expression classes `Select`, `Union`, `Intersect`, `Except`, `Command`, `Insert`, `Set`, `Copy`, `With`, `CTE`, `Delete`, `Into`, `Lock`, `Table`, `Identifier`, `Dot`, and `Anonymous`. The full-tree walker is `Expression.walk()`; a table stores its relation in `Table.this`, schema in `Table.db`, and optional database in `Table.catalog`. Quoted and `U&` escaped identifiers decode to `Identifier` nodes; casing is then normalized with `casefold()`. Qualified function calls are `Dot` nodes around a typed or `Anonymous` function. Typed calls observed in the supported examples include `Count`, `Lower`, `TimestampTrunc` (`date_trunc`), `Extract` (`date_part`), `TimeToStr` (`to_char`), `ExplodingGenerateSeries`, `Explode` (`unnest`), `JSONExtract`, and `JSONExtractScalar`.

`sqlglot.parse(..., read="postgres", error_level=ErrorLevel.RAISE)` raises `ParseError` for malformed SQL but still returns `Command` for `EXPLAIN`, `SHOW`, and `DO`; unsupported-command fallback also emits a logger warning. The implementation rejects every `Command` as VAL-003 and all Python parser warnings attached to a query tree as VAL-010. Parse calls set the inspected `Parser.error_message_context` option to zero so SQLGlot's unsupported-syntax warning cannot print query text. Parsing `SELECT 1;` yields one `Select`; trailing-comment semicolon artifacts can be `Semicolon` expressions, while leading/repeated empty separators produce `None` entries. The validator ignores a trailing `Semicolon` artifact but rejects `None` entries and multiple query roots as VAL-002. These behaviors are covered by the corpus.

**Rule mapping note:** VAL-012 describes EXPLAIN-option checks, while this phase's contract rejects all EXPLAIN user text and every `Command` root as VAL-003. Accordingly VAL-012 is defined with its static message but is reserved for the later `explain_query` validation path; the Phase 2 validator corpus expects VAL-003 for EXPLAIN. No security-spec text was changed.

### pydantic-settings 2.16.4

A minimal `BaseSettings` subclass using `SettingsConfigDict(env_prefix="DATABRIDGE_")` read `DATABRIDGE_VALUE=works` as the field value `works`. The configured prefix is applied to environment variable names as required.

## Approved decisions (with conditions)

### D-2: Async versus sync SQLAlchemy

**Approved by owner (with conditions):** use SQLAlchemy Core's async engine with psycopg 3 (`postgresql+psycopg://`) as AD-007 proposes. The installed dialect constructed an `AsyncEngine`, and its `run_sync` bridge supports SQLAlchemy's synchronous Inspector API without requiring an async Inspector. This matches the MCP server's async request lifecycle and avoids blocking it during database work. Pool and session options can be supplied during engine creation. T1.3 must verify a real async psycopg connection on Windows: psycopg async is known not to work with the default `ProactorEventLoop`. If it fails, use the selector event loop or a sync engine in a threadpool. T1.1 verified construction and APIs only; transaction behavior, options, and startup checks still require implementation and tests in T1.3.

**T1.3 verification:** a real async psycopg `SELECT 1` passed on Windows using the selector event-loop policy. The policy is now selected only inside `main()`, not at module import. Engine option, read-only-role, privileged-role rejection, and write denial integration tests passed against the seeded database. The startup role check now rejects `CREATE` on any schema and membership in any other role, matching database-spec section 2.

### D-3: MCP API and structured output

**Approved by owner (with conditions):** use the high-level `FastMCP` helper for stdio registration, tool descriptions, annotations, and structured success results. The first sub-task of T1.6 is a protocol test proving that a tool failure returns `isError=true` with our JSON error body. If FastMCP cannot meet that wire contract cleanly, use the low-level `Server` with `CallToolResult`. This does not change the MCP tools spec's result contract.

**T1.6 verification:** the MCP SDK 1.30.0 stdio subprocess test passed for handshake, tool discovery, schema-tool calls, and the error contract. FastMCP accepts a `CallToolResult` returned by a registered tool and transmits it directly; the implementation uses this for errors so the JSON `ErrorEnvelope` is not prefixed by an exception message. FastMCP remains the registration and lifecycle API; the low-level server was not needed.

### D-6: Dependency pinning policy

**Approved by owner (with conditions):** pin SQLGlot exactly to `30.40.0` in `pyproject.toml` because validator outcomes depend on its AST behavior. Generate a constraints file for the other packages at the end of Phase 1, on Linux or in Docker. The Dockerfile must install with that constraints file. Keep other direct dependency ranges bounded by tested compatibility and record the supported lock-generation/update procedure.

## Notes for Phase 2

### Phase 3 implementation notes

- `explain_query` wraps only SQL regenerated from the validated SQLGlot AST in
  server-owned `EXPLAIN (FORMAT JSON)` and runs it inside the same read-only,
  timeout-bounded transaction. The `ANALYZE` option is never emitted. Plan summaries
  walk PostgreSQL's plan tree in deterministic order and report only supplied fields.
- Query audit records are append-only JSON lines at `audit_log_path`. Quoted SQL
  literals are masked before persistence because a query literal can contain a
  credential or token. This preserves query structure while protecting literal values.

### Phase 4 implementation notes

- `constraints.txt` was generated by installing the project and development extras
  in `python:3.12-slim`, then freezing the environment. It pins the project and
  installed runtime/development dependency graph, including SQLGlot 30.40.0.
  Docker installs the application with that constraints file.
- Overall coverage needs `COVERAGE_PROCESS_START=pyproject.toml` to instrument
  the separate stdio server process. Coverage parallel data is combined by
  pytest-cov; without subprocess coverage, the suite reported only 79.39%.

SQLGlot parses `EXPLAIN` as a `Command` fallback with a warning. Reject any `Command` fallback, and evaluate `error_level=RAISE` during validator design. In T2.1, probe `SHOW`, `DO`, `CALL`, `PREPARE`, `EXECUTE`, `LISTEN`, `NOTIFY`, `VACUUM`, and `LOCK` to establish their representations and ensure fail-closed rejection.

### T2.5-T2.8 executor and defense testing

**SQLAlchemy 2.0.59 / psycopg 3.3.10 probes:** `AsyncConnection.stream()` returns an `AsyncResult` backed by a server-side cursor, and `AsyncConnection.run_sync()` can execute a synchronous SQLAlchemy `Connection` callback in the async connection context. The implementation uses `Connection.execution_options(stream_results=True)`, public `CursorResult.cursor.description`, and `CursorResult.fetchmany()` to read column metadata and at most `page_size + 1` rows. psycopg's installed `adapters.types.get(oid)` registry reports known PostgreSQL type names and array OIDs; an unregistered/custom OID is labeled `unknown` without an extra catalog query.

Pagination embeds only `ValidatedQuery.expression.sql(dialect="postgres")` in a SQLAlchemy `text()` wrapper. Page size and offset remain bound parameters. The query's AST root is checked only to choose whether a wrapper is syntactically valid for validator-bypass tests; normal `execute_query` always validates first. `SELECT INTO` and non-query roots are passed as AST-generated statements so the READ ONLY transaction and runtime role can be tested independently of L1. Timeout settings for statement, lock, and idle-in-transaction use environment-backed defaults of 5000 ms, 1000 ms, and 10000 ms respectively.

**COPY limitation:** SQLGlot 30.40.0 parses `COPY customers TO PROGRAM 'true'` into a `Copy` tree but PostgreSQL-dialect serialization emits `COPY customers TO PROGRAM WITH (true)`, which PostgreSQL rejects with 42601. Since execution must use AST-regenerated SQL, the executor integration test cannot use that malformed serialization to prove the COPY privilege boundary. `test_AC_005_copy_program_is_denied_by_database_role` sends the exact benign `COPY ... PROGRAM 'true'` statement directly to PostgreSQL inside `BEGIN READ ONLY`, and observes the database role's denial. No SQLGlot behavior or security rule was changed.

**Session-setting hardening:** a live probe confirmed PostgreSQL permits `set_config()` inside a READ ONLY transaction. The role-init script now revokes PUBLIC EXECUTE on `pg_catalog.set_config(text,text,boolean)`, following database-spec section 2's hardening option. The integration test applies the same idempotent revoke using the admin test URL before testing the runtime role; the running local database therefore retains this ACL hardening after the test run. L1's non-overridable validator denial remains in place.

## Check results

| Command | Result observed |
|---|---|
| `.venv\\Scripts\\python.exe -m pip install -e ".[dev]"` | Exit 0 after network access was allowed; editable project and dev dependencies installed. |
| `.venv\\Scripts\\python.exe -m ruff check .` | Passes with no findings. A docstring in `src/databridge/execution/__init__.py` was shortened to fix the scaffold's `E501`; this small fix was outside original T1.1 scope. |
| `.venv\\Scripts\\python.exe -m ruff format --check .` | Exit 0: `25 files already formatted`. |
| `.venv\\Scripts\\python.exe -m mypy src` | Exit 0: `Success: no issues found in 9 source files`. |
| `.venv\\Scripts\\python.exe -m pytest` | Exit 5 (confirmed via PowerShell `$LASTEXITCODE`): `collected 0 items` / `no tests ran`; expected for the current empty test suite. No warnings. |

The pytest settings in `pyproject.toml` were updated to set `asyncio_default_fixture_loop_scope` and disable the cache provider, addressing the deprecation warning and avoiding cache writes. This small fix was outside original T1.1 scope. No application functionality was implemented, no database connection was made, and Docker was not started.
