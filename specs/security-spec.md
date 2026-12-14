# Security Specification

**Status:** Draft v0.1 | **Requirements:** SEC-001 to SEC-015, NFR-009

## 1. Threat model

**Assets:** database contents (integrity, confidentiality), database availability, host filesystem/network reachable from the database host, credentials.

**Adversary:** the model's generated SQL. It may be buggy, manipulated by prompt injection (for example malicious text stored in a table that the model reads and then obeys), or deliberately adversarial. The human operator and MCP client are trusted.

**Attack goals considered:** data modification or destruction; privilege escalation; reading server files or reaching the network via PostgreSQL features; denial of service (long queries, huge results, lock holding); weakening protections via session settings; credential or metadata leakage.

## 2. Principle: defense in depth

No single layer is trusted. Each layer must independently block the attacks it is responsible for, and later layers must still protect the system if an earlier one is bypassed (for example, due to a parser differential between SQLGlot and PostgreSQL).

| Layer | Mechanism | Primary protection | Requirement |
|-------|-----------|--------------------|-------------|
| L1 | SQLGlot AST validation (allowlist-based) | Reject unsafe structure before it reaches the DB | SEC-001/002/008/009/012/014 |
| L2 | Least-privilege read-only role | Writes impossible by privilege | SEC-003 |
| L3 | `READ ONLY` transaction, always rolled back | Writes rejected by PostgreSQL even if privileged | SEC-004 |
| L4 | Server-side timeouts | Bounded execution and lock time | SEC-005 |
| L5 | Row and byte limits, bounded fetch | Bounded memory and context size | SEC-006/007 |
| L6 | Schema allowlist and catalog restrictions | Limit what can be read or discovered | SEC-014, FR-011 |

## 3. L1: SQLGlot AST validation

### 3.1 Process
1. Reject input longer than `DATABRIDGE_MAX_QUERY_LENGTH` (VAL-011) or empty/whitespace.
2. Parse with `sqlglot` using the **postgres dialect**. Parse errors are rejected (VAL-001); we do not retry with other dialects.
3. Require exactly one statement (VAL-002); reject trailing statements after a semicolon.
4. Require the root to be a `SELECT` or set operation of SELECTs (`UNION/INTERSECT/EXCEPT`), optionally with `WITH` (VAL-003).
5. Walk the **entire** tree (including CTEs, subqueries, set-operation branches, lateral joins, scalar subqueries) and check every node against the allowlist of node types (VAL-004, VAL-010). Unknown node types, `Command`, or opaque/unsupported expressions are rejected (fail closed, SEC-012).
6. Apply the construct, function and relation policies below.

The validator is a pure function: `validate(sql, policy) -> ValidatedQuery | QueryRejected(rule_id, message)`. It never contacts the database.

### 3.2 Allowed (initial)
`SELECT` with `WHERE`, `GROUP BY`, `HAVING`, `ORDER BY`, `LIMIT/OFFSET`, `DISTINCT`, joins (inner/left/right/full/cross/lateral), subqueries, set operations, **read-only** CTEs, window functions, `CASE`, casts, standard operators, literals, and allowlisted functions.

### 3.3 Prohibited
| Rule | Construct | Notes |
|------|-----------|-------|
| VAL-003 | Any non-query root: `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, `DROP`, `ALTER`, `CREATE`, `GRANT`, `REVOKE`, `COMMENT`, `VACUUM`, `ANALYZE`, `REINDEX`, `CLUSTER`, `REFRESH`, `LOCK`, `DO`, `CALL`, `LISTEN/NOTIFY`, `PREPARE/EXECUTE/DEALLOCATE`, `DECLARE/FETCH/CLOSE`, `COPY`, `SET/RESET/SHOW`, `BEGIN/COMMIT/ROLLBACK/SAVEPOINT`, `SET ROLE/SESSION AUTHORIZATION` | Whole-statement rejection |
| VAL-004 | DML/DDL nodes **anywhere** in the tree | Blocks **writable CTEs** (`WITH x AS (DELETE ... RETURNING *) SELECT ...`) and nested writes |
| VAL-005 | `SELECT ... INTO` (creates a table) | Check the `INTO` clause on every SELECT node |
| VAL-006 | Locking clauses: `FOR UPDATE/SHARE/NO KEY UPDATE/KEY SHARE` | Acquire row locks even in read-only contexts; blocks writers |
| VAL-007 | Denylisted functions (section 3.4) | Non-overridable |
| VAL-008 | Functions not on the allowlist | Configurable allowlist; default-deny |
| VAL-009 | References to blocked schemas/relations (section 3.5) | Includes unqualified resolution tricks via `search_path` |
| VAL-010 | Unsupported/unknown AST nodes, `Command` nodes, anonymous constructs the validator cannot classify | Fail closed |
| VAL-011 | Query over length limit | Cheap DoS guard |
| VAL-012 | `EXPLAIN` options other than `FORMAT JSON`/`COSTS`/`VERBOSE` supplied by user; `ANALYZE` always | See section 8 |

### 3.4 Dangerous PostgreSQL functions (denylist, never overridable)
Non-exhaustive initial set, to be reviewed against the PostgreSQL 16 function catalog in Phase 2:

- **Delay / DoS:** `pg_sleep`, `pg_sleep_for`, `pg_sleep_until`, advisory locks (`pg_advisory_lock*`, `pg_advisory_xact_lock*`, `pg_try_advisory_*`).
- **Filesystem:** `pg_read_file`, `pg_read_binary_file`, `pg_ls_dir`, `pg_ls_*dir`, `pg_stat_file`, `lo_import`, `lo_export`, `lo_*` large-object functions.
- **Settings/session control:** `set_config`, `pg_reload_conf`, `pg_rotate_logfile`.
- **Backend control:** `pg_terminate_backend`, `pg_cancel_backend`.
- **Dynamic SQL executors (bypass the AST):** `query_to_xml`, `query_to_xml_and_xmlschema`, `table_to_xml*`, `cursor_to_xml*`, `database_to_xml*`, `schema_to_xml*`.
- **Remote/extension access:** `dblink*`, `postgres_fdw` objects, `pg_catalog.pg_*` introspection functions exposing server internals (e.g. `pg_current_logfile`, `pg_stat_get_*` of other sessions) unless explicitly allowlisted.
- **Sequences:** `nextval`, `setval` (also blocked by read-only transactions; double coverage).

**Qualified names:** function names are normalized (schema-qualified, quoted, mixed-case and Unicode-escaped forms resolve to the same canonical name) before comparison. Calls with schema qualification other than `pg_catalog` or an allowed schema are rejected.

### 3.5 Relation and catalog policy (SEC-014, FR-011)
- Queries may reference relations only in allowed schemas.
- Blocked regardless of config: `pg_authid`, `pg_shadow`, `pg_user_mapping`, `pg_largeobject`, `pg_file_settings`, `pg_hba_file_rules`, `pg_stat_activity` (query text leakage), and anything in `information_schema`/`pg_catalog` not on an explicit read allowlist (e.g. `information_schema.columns` is *not* needed because schema tools exist).
- Unqualified table names are resolved against the allowed schemas only; the server sets a fixed `search_path` per transaction (`SET LOCAL search_path`) so a model cannot depend on session state.

### 3.6 SQL injection
- DataBridge executes *model-authored SQL by design*; "injection" here means SQL that escapes the intended read-only envelope. That is handled by L1-L6, not by parameterization.
- All **server-authored** SQL (schema discovery, EXPLAIN wrapper, pagination wrapper) uses bound parameters or SQLAlchemy constructs; identifiers are never concatenated from tool input (SEC-015). Pagination values are integers validated by Pydantic.
- Comments, whitespace tricks, dollar-quoting, Unicode, case variation and encoded identifiers must not change the verdict, because validation is on the AST, not on text.

## 4. L2: Read-only role (SEC-003)
See [database-spec.md](database-spec.md) section 2. Guarantee: a connection authenticated as `databridge_ro` cannot modify data, create objects or read server files, independent of the validator. The server verifies this at startup and refuses to run otherwise.

## 5. L3: Read-only transactions (SEC-004)
Every query runs inside `BEGIN READ ONLY` and ends in `ROLLBACK`. PostgreSQL rejects writes with SQLSTATE `25006` even for a privileged user. The validator blocks `SET TRANSACTION` / `set_config` so the mode cannot be altered from inside the transaction. Limitation: read-only transactions do **not** stop side-effect-free-but-expensive operations (e.g. `pg_sleep`, advisory locks, heavy joins); L1, L4 and L5 cover those.

## 6. L4: Timeouts (SEC-005)
`SET LOCAL statement_timeout`, `lock_timeout` and `idle_in_transaction_session_timeout` per transaction, plus role-level defaults as backstop. Timeout produces `TIMEOUT` (SQLSTATE `57014`) with a hint to add filters or `LIMIT`. Client-side cancellation is secondary; the database is the enforcer.

## 7. L5: Row, response and memory limits (SEC-006, SEC-007)
- `page_size` default `DATABRIDGE_DEFAULT_PAGE_SIZE`, never above `DATABRIDGE_MAX_PAGE_SIZE`; values above the max are clamped and the clamp is reported.
- The server fetches at most `page_size + 1` rows (to compute `has_more`) via a bounded fetch, never `fetchall()`.
- Serialized response size is measured; if it exceeds `DATABRIDGE_MAX_RESPONSE_BYTES`, rows are dropped from the end and `truncated = true`, `truncation_reason = "response_size"` is returned. Long cell values (text/bytea/json) are truncated with an explicit marker and original length.
- Truncation is **never silent**.

## 8. EXPLAIN safety (SEC-010)
- `explain_query` accepts only the SQL to explain; the server constructs `EXPLAIN (FORMAT JSON) <validated statement>` itself.
- The inner statement passes the full L1 pipeline first. User-provided `EXPLAIN` text is rejected (VAL-003/012).
- `ANALYZE` is **never** used because it executes the statement (including side effects of functions). Planning is also subject to timeouts and read-only transaction.
- Plans can reveal schema details and statistics; they are limited to allowed schemas by L1/L6.

## 9. Error and secret hygiene (SEC-011, NFR-009)
- Errors returned to clients contain the database message and hints, but never the connection string, password, file paths of the host, or Python stack traces.
- Credentials exist only in environment variables; configuration objects redact secrets in `repr`/logs. `.env` is git-ignored; `.env.example` contains placeholders only.
- Audit logs store query text; operators must treat the audit file as sensitive (it may contain literal values).

## 10. Security guarantees, limitations and assumptions

**Guarantees (when deployed per spec)**
- G1: No data or schema modification is possible through DataBridge, enforced independently by L2 and L3.
- G2: Any single query's runtime, returned rows and response size are bounded (L4, L5).
- G3: Rejection is fail-closed: syntax the validator does not understand is rejected, not executed.
- G4: Every attempt, including rejections, is auditable.

**Limitations (stated honestly)**
- L-1: **Parser differential risk.** SQLGlot is not PostgreSQL's parser. Allowlisting plus L2/L3 reduce, but do not eliminate, this risk. Parser upgrades require re-running the full attack suite.
- L-2: **Confidentiality is only as strong as grants.** Anything `databridge_ro` can read can be returned to the model. Use views/column grants for sensitive data.
- L-3: **Prompt injection through data** can steer the model; DataBridge limits damage (read-only, bounded) but cannot prevent exfiltration of readable data into the conversation.
- L-4: **Expensive-but-allowed queries** (large joins, recursive CTEs, `generate_series`) are bounded by timeout but still consume database resources until cancelled.
- L-5: Extensions and non-default configurations (e.g. `dblink`, custom functions with `SECURITY DEFINER`) can add side effects; SECURITY DEFINER functions are denied by the allowlist unless explicitly added.
- L-6: Single-user trust model; no per-user authorization or rate limiting in v1.

**Assumptions**
- A-1: The operator provisions `databridge_ro` as specified and does not run the server as a superuser.
- A-2: PostgreSQL is patched and not configured to give `PUBLIC` dangerous privileges.
- A-3: The host running the MCP client and server is trusted.

## 11. Security testing requirements
Detailed catalog and IDs in [testing-spec.md](testing-spec.md) section 6. Minimum: a versioned attack corpus (every prohibited construct, bypass encodings, dangerous functions, resource-exhaustion cases) run through (a) the validator alone, (b) the full tool path, and (c) the database layer with the validator deliberately bypassed to prove L2-L4 independently. Every newly found bypass becomes a permanent regression test. Never weaken a rule to make a test pass; fix the test or escalate (see AGENTS.md).
