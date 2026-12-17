# Phase 2 security review

Review against `specs/security-spec.md` sections 3-9 after T2.5-T2.8. Statuses describe the code and tests present in this repository, not a general PostgreSQL guarantee.

| Requirement | Status | Evidence |
|---|---|---|
| SEC-001 | Verified | `tests/unit/test_validator.py`; `tests/security/test_attack_corpus.py`; `test_AC_004_mcp_corpus_rejections_leave_seed_counts_unchanged` |
| SEC-002 | Verified | Multi-statement corpus verdicts through the validator and MCP tool path |
| SEC-003 | Verified | `test_SEC_003_read_only_role_passes_startup_check`; read-only role bypass tests; admin role fails startup safety checks |
| SEC-004 | Verified | `test_AC_005_validator_bypass_is_blocked_by_read_only_role`; `test_AC_005_admin_role_is_blocked_by_read_only_transaction`; COPY PROGRAM direct database test |
| SEC-005 | Verified | `test_AC_006_statement_timeout_cancels_query_and_pool_connection_is_clean` |
| SEC-006 | Verified | `test_SEC_006_fetch_bounded_uses_only_page_plus_one_rows`; pagination and page-size integration tests |
| SEC-007 | Verified | `test_SEC_007_response_size_drops_trailing_rows_with_explicit_reason`; long-cell and wide-row integration test |
| SEC-008 | Verified | Validator hard-denylist and attack-corpus tests; `set_config` PUBLIC EXECUTE revoke test path |
| SEC-009 | Verified | Prohibited statements, CTE writes, SELECT INTO, and locks are checked in the validator corpus and database bypass tests |
| SEC-010 | Not yet | `explain_query` is outside this phase and is not implemented |
| SEC-011 | Verified | Sanitized query errors and existing configuration secret-redaction tests; SQL text is not copied into database error responses |
| SEC-012 | Verified | Unknown-node, parser-warning, and unexpected-exception validator tests; corpus rule assertions |
| SEC-013 | Not yet | Audit logging for query attempts is not implemented in this phase |
| SEC-014 | Verified | Catalog relation/function cases in the corpus, including bare, quoted, qualified, and escaped names |
| SEC-015 | Verified | SQLAlchemy-quoted configured search path test; pagination uses bound integer parameters |

## Residual risks and limits

- SQLGlot and PostgreSQL can parse or serialize syntax differently. SQLGlot 30.40.0 is pinned and its attack corpus is a required regression suite. Its `COPY ... PROGRAM` serializer mismatch is covered with a direct database-role test instead of executor serialization.
- Custom PostgreSQL type OIDs absent from psycopg's installed type registry are returned with type `unknown`; no runtime catalog query is made to resolve them.
- A server-side cursor limits the number of rows fetched, but PostgreSQL/psycopg materializes each cell before the result builder can truncate it. A single unusually large cell can therefore consume memory before response-size enforcement.
- Read-only transaction timeouts and row/response limits bound normal requests, but allowed complex queries can consume database resources until PostgreSQL cancels them.
- This phase does not implement `explain_query` (SEC-010), audit logging (SEC-013), per-user authorization, or rate limiting. Those guarantees must not be claimed until their tasks are complete.
- The runtime role can read every table/column granted to it. Use PostgreSQL grants or views to restrict sensitive data.
