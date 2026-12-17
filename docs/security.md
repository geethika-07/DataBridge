# Security model

DataBridge assumes model-generated SQL is adversarial. Its protections are effective when the server is deployed with the restricted database role and trusted local MCP client described here.

## Guarantees

- The validator parses one PostgreSQL statement with SQLGlot and rejects non-query roots, writes, unsafe functions, locking clauses, blocked schemas/catalogs, and syntax it cannot classify.
- The runtime role has SELECT access only to operator-granted allowed schemas. It is not an administrator.
- Query and EXPLAIN requests run in explicit READ ONLY transactions that are rolled back. EXPLAIN never includes ANALYZE.
- PostgreSQL statement, lock, and idle transaction timeouts limit work. Page sizes, row fetching, cells, plans, and serialized responses are bounded.
- Query attempts are written as JSONL audit records. Quoted SQL literals are masked before persistence.
- MCP stdout carries protocol frames; diagnostics use stderr and the audit file.

## Limitations

- SQLGlot is not PostgreSQL's parser. An AST/parser differential remains possible; upgrades require the complete attack suite.
- The application exposes all data the runtime role can read. Use grants or views to limit sensitive rows/columns.
- Prompt injection in database contents can influence the assistant and can cause readable data to be returned into its conversation.
- Allowed expensive statements can consume database resources until PostgreSQL cancels them. A cell is materialized by the driver before the response serializer can truncate it.
- Extensions and custom functions can change behavior. Default-deny functions reduce this risk but cannot model every custom database installation.
- This is a single-user local trust model. There is no per-user authorization, rate limiting, or remote transport.
- Audit records retain query structure and non-quoted text. The audit directory should be protected and rotated by the operator.

## Assumptions

1. The operator provisions `databridge_ro` as documented and never runs the server as a superuser.
2. PostgreSQL is patched and `PUBLIC` is not granted dangerous privileges.
3. The host running the MCP client and server is trusted.

These assumptions follow `specs/security-spec.md` section 10. See the [evidence table](security-review.md) for requirement-by-requirement test status.
