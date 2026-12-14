# Architecture Specification

**Status:** Draft v0.1 | **Requirements:** FR-001-011, NFR-001-009, SEC-001-015

## 1. System overview

```
┌────────────────────┐   MCP over stdio    ┌──────────────────────────────┐   SQL (read-only)   ┌──────────────┐
│ MCP client         │ ──────────────────► │ DataBridge MCP server        │ ──────────────────► │ PostgreSQL   │
│ (Claude Desktop)   │ ◄────────────────── │  tools → security → execution│ ◄────────────────── │ (read-only   │
│ understands the    │  structured results │  audit log, config           │   bounded results   │  role)       │
│ user, writes SQL   │                     └──────────────────────────────┘                     └──────────────┘
└────────────────────┘
```

Responsibilities are split deliberately:

- **MCP client / LLM:** natural-language understanding, SQL authoring, explaining results.
- **DataBridge:** schema discovery, SQL validation, safe execution, limits, structured errors, audit.
- **PostgreSQL:** final authority on permissions, read-only enforcement and timeouts.

## 2. MCP client-server interaction

1. Client spawns `databridge` as a subprocess and speaks MCP JSON-RPC over stdin/stdout (FR-010).
2. Client performs the MCP initialize handshake and calls `tools/list` to discover the five tools.
3. The model selects tools and supplies arguments; the client sends `tools/call`.
4. DataBridge returns a structured result or a structured error (see [mcp-tools-spec](mcp-tools-spec.md)).

**stdout is protocol-only** (NFR-006). Logging goes to stderr; audit records go to a file. A stray `print()` would corrupt the protocol stream, so this is covered by a protocol test.

## 3. Request data flow (`execute_query`)

```
tools.execute_query            parse + validate tool arguments (schemas/)
  └► security.validator        SQLGlot parse → AST policy check → ValidatedQuery | QueryRejected
  └► execution.executor        acquire pooled connection
        BEGIN READ ONLY → SET LOCAL timeouts → run paginated statement
        fetch at most page_size+1 rows (detect "has_more") → ROLLBACK
  └► execution.results         enforce byte cap, build ResultPage
  └► audit.logger              record query, duration, rows, status
  └► tools.execute_query       return structured response
Any exception ─► execution.errors maps to ErrorEnvelope (category, SQLSTATE, hint) ─► audit ─► client
```

`explain_query` follows the same path but wraps the validated statement as `EXPLAIN (FORMAT JSON) <stmt>` (never `ANALYZE`).
Metadata tools (`list_tables`, `describe_table`, `get_schema_context`) use `database.inspector` and skip the validator, because they never run user-supplied SQL (SEC-015).

## 4. Module responsibilities (`src/databridge/`)

| Module | Responsibility | May depend on |
|--------|----------------|---------------|
| `server.py` | Create the MCP server, register tools, manage lifespan (engine start/stop). Contains no business logic. | `tools`, `config`, `database` |
| `config.py` | Typed settings from environment (pydantic-settings); validates ranges; redacts secrets in `repr`. | stdlib, pydantic |
| `database/` | Engine and pool creation, connection options, schema inspection (SQLAlchemy `Inspector`), schema allowlist filtering. | `config`, `schemas` |
| `security/` | SQL validator (SQLGlot), policy definitions (allowed nodes, function allow/denylists, blocked schemas), rejection reasons with rule IDs. Pure functions; no database access. | `schemas`, `config` |
| `execution/` | Read-only transaction runner, pagination, result building and size limiting, EXPLAIN builder, DB-error → `ErrorEnvelope` mapping and hints. | `database`, `security`, `schemas`, `audit` |
| `schemas/` | Pydantic models: tool inputs/outputs, `ErrorEnvelope`, `ErrorCategory`, `ValidatedQuery`. | pydantic |
| `audit/` | Structured JSON-lines audit logger and stderr diagnostics setup. | `config`, `schemas` |
| `tools/` | Thin MCP handlers: validate arguments, call services, shape the response. | everything below `server` |

**Dependency rules (enforced in review):**
- `security/` never imports `database/` or `execution/`. It must be testable with no database.
- Nothing imports `tools/` or `server.py` except `server.py` → `tools/`.
- No module builds SQL by string-formatting user input.
- Circular imports are a design error, not something to work around.

> **Structural note:** the originally proposed `logging/` package is named `audit/` to avoid confusion with Python's stdlib `logging`. Diagnostic logging uses stdlib `logging` configured in `audit/`.

## 5. Database connection lifecycle

1. **Startup:** load and validate config → create the SQLAlchemy engine with the read-only role, pool limits and session options → run a lightweight connectivity check → verify role safety (not superuser, `default_transaction_read_only` on) and **refuse to start** if checks fail (fail closed).
2. **Per request:** check out a pooled connection → open read-only transaction → run → always roll back → return connection to pool (reset on return).
3. **Shutdown:** dispose the engine; flush audit log.
4. **Failure:** pool exhaustion or connection loss produces `DATABASE_UNAVAILABLE`; the server stays up and retries on the next request.

Details in [database-spec.md](database-spec.md).

## 6. Error handling

- All failures converge on a single `ErrorEnvelope` (category, message, SQLSTATE, detail, hint, context).
- Categories are a closed enum defined in [mcp-tools-spec.md](mcp-tools-spec.md) section 7.
- Unexpected exceptions become `INTERNAL_ERROR` with a correlation ID; details go to stderr only (NFR-009).
- Security rejections are *expected outcomes*, not exceptions that crash a request; they carry a rule ID (e.g. `VAL-005`).

## 7. Architectural decisions and trade-offs

| ID | Decision | Rationale | Trade-off / alternative |
|----|----------|-----------|-------------------------|
| AD-001 | **stdio transport** | Native fit for Claude Desktop; no network surface or auth to build. | No remote/multi-user access. Streamable HTTP is a possible future ADR. |
| AD-002 | **Layered security: SQLGlot AST + DB role + read-only txn + timeouts + limits** | Parser differences and unknown PostgreSQL features make any single layer insufficient. | More code and more tests than validation alone. |
| AD-003 | **Allowlist-first validation, fail closed** | Unknown syntax is rejected rather than guessed safe. | Some legitimate queries rejected until allowlists expand. |
| AD-004 | **Server runs SQL; the LLM writes SQL** | Avoids embedding an LLM; keeps the server deterministic and testable. | Hints are rule-based (e.g. closest-name matching), not generative. |
| AD-005 | **Stateless offset pagination** over the validated query | No server-side cursor state or cleanup; simple and robust. | Results can shift between pages without a stable `ORDER BY`; documented in tool output. |
| AD-006 | **Audit log as JSON lines file, not a database table** | The runtime role is read-only and must stay so; avoids a write path to the target DB. | Needs log rotation by the operator; no built-in querying. |
| AD-007 | **SQLAlchemy Core (no ORM); async engine with psycopg 3** *(pending approval)* | Core fits raw-SQL workloads; async avoids blocking the MCP event loop. | Async adds complexity; sync-in-threadpool is the fallback. See implementation-plan open decisions. |
| AD-008 | **pydantic-settings for configuration** | Typed, validated env loading. | One more dependency. |
