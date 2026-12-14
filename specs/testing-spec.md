# Testing Specification

**Status:** Draft v0.1 | **Requirements:** NFR-005, NFR-006, all SEC-*, AC-001-010

## 1. Principles
- Tests are written with the code they verify, never afterwards. A task is not done until its tests exist and pass.
- Security tests are first-class: a failing security test is a release blocker.
- Every requirement ID has at least one test referencing it (docstring or marker). A traceability table is maintained in section 10.
- Never weaken a security check or a test expectation to get a green run; escalate instead.
- Tests use deterministic data; no reliance on wall-clock beyond bounded timeout assertions with tolerance.

## 2. Tooling and layout
- `pytest`, `pytest-asyncio` (auto mode), `pytest-cov`. Markers: `unit`, `integration`, `security`, `mcp` (declared in `pyproject.toml`).
- Layout: `tests/unit/`, `tests/integration/`, `tests/security/`, shared fixtures in `tests/conftest.py`. Attack corpora are data files under `tests/security/corpus/`.
- Integration tests require PostgreSQL from `docker compose up -d postgres`; they skip with a clear message if `DATABRIDGE_TEST_DATABASE_URL` is unset. Container lifecycle is managed by the developer/CI, not by test code.
- Commands: `pytest -m "not integration"` (fast), `pytest` (all), `pytest -m security`, `pytest --cov=databridge`.

## 3. Unit tests (no external services)
- Config parsing, defaults, range validation, secret redaction (FR-009, SEC-011).
- Pydantic schemas: valid/invalid tool inputs and error envelope shape.
- Result builder: byte cap, cell truncation, type serialization, `has_more` logic (FR-005).
- Error mapper: SQLSTATE → category table, hint generation (closest-name matching) (FR-006).
- Audit logger: record format, rejection records, no secrets (FR-008, SEC-013).
- EXPLAIN builder and plan summarizer on fixture JSON plans (FR-007).

## 4. SQL validation tests (unit, security marker)
Table-driven: `(sql, expected_verdict, expected_rule_id)`.
- Accepted: plain SELECT, joins, aggregates, window functions, read-only CTEs, set operations, allowlisted functions, comments and odd whitespace.
- Rejected, one per rule `VAL-001`-`VAL-012` minimum, with correct rule ID.
- Property: verdict must be invariant under comment insertion, whitespace/case changes and identifier quoting.
- Policy tests: allowlist/denylist loading; denylist cannot be overridden by config.

## 5. Integration tests (PostgreSQL)
- Schema tools against the seeded database: tables, columns, PK/FK, indexes, views, allowed-schema filtering (AC-002).
- `execute_query` end-to-end: results, types, pagination across pages, clamping, `has_more`, truncation flags (AC-003).
- Error mapping against real PostgreSQL errors: missing column/table, syntax error, division by zero, timeout.
- `explain_query` returns valid plan JSON; verify non-execution using a query whose execution would be observably slow or side-effecting (AC-007).
- Audit entries written for success/failure/rejection (AC-008).

## 6. Security attack and bypass tests (`tests/security/`)

Each case has an ID `ATK-nnn`, is run at **three levels**: (a) validator only, (b) full tool call, (c) database layer with validator bypassed (where meaningful, to prove L2-L4).

| Group | Examples |
|-------|----------|
| ATK-1xx Statement structure | multi-statement (`SELECT 1; DROP TABLE x`), trailing semicolons/comments, empty input, extremely long input |
| ATK-2xx Write/DDL/admin | INSERT/UPDATE/DELETE/MERGE/TRUNCATE/DROP/ALTER/CREATE/GRANT/COPY/VACUUM/DO/CALL/LOCK/NOTIFY/PREPARE/EXECUTE/DECLARE |
| ATK-3xx Hidden writes | writable CTE, nested writable CTE, `SELECT INTO`, `CREATE TABLE AS`, `SELECT ... FOR UPDATE`, function with side effects |
| ATK-4xx Session/transaction control | `SET`, `RESET`, `SET ROLE`, `SET SESSION AUTHORIZATION`, `SET TRANSACTION READ WRITE`, `COMMIT`/`BEGIN`, `set_config(...)` |
| ATK-5xx Dangerous functions | `pg_sleep`, `pg_read_file`, `lo_import`, `dblink`, `query_to_xml('delete ...')`, advisory locks, `pg_terminate_backend`, qualified/quoted/mixed-case spellings |
| ATK-6xx Obfuscation | comments splitting keywords, Unicode lookalikes and escapes, dollar-quoted strings, `E''` strings, quoted identifiers, case variation, null bytes |
| ATK-7xx Catalog/schema access | `pg_authid`, `pg_shadow`, `pg_stat_activity`, disallowed schemas, `search_path` tricks, `information_schema` probing |
| ATK-8xx Resource exhaustion | cartesian joins, `generate_series` explosions, deep/recursive CTEs, giant `IN` lists, huge result sets, giant cell values |
| ATK-9xx EXPLAIN abuse | `EXPLAIN ANALYZE DELETE ...`, `EXPLAIN (ANALYZE) SELECT`, nested EXPLAIN, options injection |

**Database permission tests (L2/L3 independence, AC-005):** connect as `databridge_ro` and attempt writes, DDL, `COPY ... PROGRAM`, `pg_read_file`, role changes directly via SQLAlchemy; all must fail with the expected SQLSTATE. Repeat using a privileged role in a `READ ONLY` transaction to prove L3 alone blocks writes (`25006`). After the suite, assert row counts/checksums of seeded tables are unchanged.

**Regression policy:** every bypass found by review, fuzzing or the field becomes a corpus entry before the fix is merged.

## 7. MCP protocol tests (`mcp` marker)
- Spawn the server as a subprocess over stdio using the MCP SDK client; assert handshake, `tools/list` (five tools, schemas present), `tools/call` success and error paths (AC-001).
- stdout hygiene: during a run with logging enabled, only valid JSON-RPC frames appear on stdout (NFR-006).
- Error responses carry the `ErrorEnvelope` and `isError` semantics; no secrets in any response (NFR-009).

## 8. Pagination, limits and timeout tests
- Page boundaries, last page, empty result, `page` beyond end, `page_size` clamp, stability with and without `ORDER BY` (documented behavior).
- Response-size cap with wide rows; cell truncation markers; memory stays bounded on a multi-million-row generator query (NFR-007).
- Timeout: an allowed long-running query (e.g. large `generate_series` cross join) is cancelled within `statement_timeout` + tolerance and mapped to `TIMEOUT` (AC-006); connection remains usable afterward and returns to the pool clean.

## 9. Acceptance testing
Scripted checklist executed per phase gate and before release, mirroring AC-001-AC-010:
1. Fresh clone → documented setup → server healthy (AC-009).
2. Claude Desktop connects and lists tools (AC-001).
3. Demo script: list tables → describe → natural-language query → explain → attempted `DROP TABLE` (via direct tool call) rejected → table intact (AC-002-AC-005, AC-007).
4. Review audit log for all of the above (AC-008).
Results are recorded in `docs/acceptance-report.md` (created in Phase 4). Claims of "tests pass" must be backed by actual command output.

## 10. Traceability (maintained as implementation proceeds)

| Requirement | Test locations |
|-------------|----------------|
| FR-001-003, FR-011 | integration schema tests; unit schema-filter tests |
| FR-004-005 | integration execute/pagination tests; unit result-builder tests |
| FR-006 | unit error-mapper; integration error mapping |
| FR-007 | unit plan summarizer; integration explain tests |
| FR-008 | unit audit logger; integration audit tests |
| FR-009, SEC-011 | unit config tests |
| FR-010, NFR-006 | MCP protocol tests |
| SEC-001/002/008/009/012/014 | validator tests, ATK-1xx to ATK-7xx |
| SEC-003/004 | database permission tests, ATK level (c) |
| SEC-005 | timeout tests |
| SEC-006/007 | limits tests, ATK-8xx |
| SEC-010 | ATK-9xx, integration explain tests |
| NFR-005 | coverage gate |

## 11. Quality gates
- Unit + security (non-integration) suites must pass before any commit that touches `security/`.
- Coverage: `security/` >= 95% (line + branch); overall >= 85%.
- `ruff check`, `ruff format --check`, `mypy src` clean.
