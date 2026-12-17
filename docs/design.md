# Design and trade-offs

DataBridge uses a small layered architecture: MCP handlers validate tool input, the SQLGlot validator parses PostgreSQL SQL into an AST and applies a default-deny policy, execution runs the regenerated statement in a bounded read-only transaction, and the JSONL audit writer records every query attempt.

## Why SQLGlot

SQLGlot exposes a typed expression tree that can be walked recursively. DataBridge validates the root, every nested expression, function, relation, writable CTE, locking clause, and catalog reference. It then executes SQL generated from the validated tree rather than the original request text. This avoids keyword-only checks and reduces parser ambiguity. SQLGlot is pinned because AST behavior is security-sensitive. SQLGlot and PostgreSQL are different parsers, so the database role and read-only transaction remain necessary independent controls.

## Why layered security

The model-authored statement is untrusted. L1 validation rejects unsupported structure; L2 database grants make writes and sensitive reads unavailable to the runtime role; L3 sets every transaction READ ONLY and rolls it back; L4 timeouts bound database work; L5 bounds fetched and serialized results; L6 restricts schemas and catalog relations. Each layer covers cases where a different layer fails or has a parser differential.

## Why stdio

MCP over stdio fits local assistant clients such as Claude Desktop and avoids adding a network listener, authentication service, or remote transport to this single-user tool. Standard output is reserved for MCP frames; diagnostics go to standard error and audit records go to a file.

## Decisions and trade-offs

| Decision | Reason | Trade-off |
|---|---|---|
| AD-001, AD-004: stdio and model-authored SQL | Native local-client integration; the model writes SQL while the server applies deterministic controls. | No remote or multi-user access. |
| AD-002, AD-003: layered, allowlist-first security | Inspect nested SQL structure and fail closed, with independent database barriers. | Some safe PostgreSQL constructs are unsupported until reviewed; operators maintain grants. |
| AD-005: offset pagination | Stateless pages and simple bounded fetches. | Pages may shift without a stable `ORDER BY`. |
| AD-006: JSONL file audit | Does not require write access to the target database. | Operators handle retention and rotation; query literals are masked. |
| SEC-010: EXPLAIN JSON without ANALYZE | Returns planner output without executing the inner statement. | Estimates are not actual runtime measurements. |
| AD-007, AD-008: SQLAlchemy Core and environment config | Async database access and typed settings with minimal layers. | Async adds complexity; configuration remains an operator responsibility. |

See [decisions.md](decisions.md) for recorded probes and dependency/runtime decisions.
