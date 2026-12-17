# Phase 4 acceptance evidence

Run date: 2026-12-17. The commands below ran on this Windows workspace. Before pytest, `TEMP` and `TMP` pointed to the repository-local `.tmp\sys` folder. Integration and coverage scripts loaded credentials from the ignored `.env` file and did not print them.

The PostgreSQL tests connected to the already-running database at `127.0.0.1:5433`. No Compose lifecycle command was run. The existing integration test applies an idempotent `REVOKE EXECUTE` on `pg_catalog.set_config(text,text,boolean)` from `PUBLIC`; that security hardening remains in place. Docker build did not connect to PostgreSQL.

## AC-001 to AC-010

| Criterion | Result | Evidence |
|---|---|---|
| AC-001 | Automated pass; **Manual** Claude Desktop check remains | `test_FR_010_NFR_006_mcp_stdio_tools_and_error_envelope` passed MCP handshake, five-tool discovery, and success/error calls. Follow the manual steps below to verify the installed Claude Desktop client. |
| AC-002 | Pass | Integration tests for `list_tables`, `describe_table`, allowed-schema filtering, missing-table suggestions, and schema context passed. |
| AC-003 | Pass | Integration tests for page boundaries, empty and beyond-end results, clamping, bounded fetch, cell truncation, and response-size limits passed. |
| AC-004 | Pass | `test_AC_004_mcp_corpus_rejections_leave_seed_counts_unchanged` rejected all 328 corpus entries marked `reject` through MCP and confirmed seeded table counts were unchanged. Zero rejection cases were accepted. The 51 `accept` entries are positive controls. |
| AC-005 | Pass | Database bypass tests rejected writes under the runtime role and a privileged role in a READ ONLY transaction; direct COPY PROGRAM denial also passed. |
| AC-006 | Pass | `test_AC_006_statement_timeout_cancels_query_and_pool_connection_is_clean` passed. |
| AC-007 | Pass | `test_AC_007_explain_plans_expensive_query_without_running_it` returned a plan promptly for a query that would exceed execution time; MCP EXPLAIN returned `analyze: false`. |
| AC-008 | Pass | The MCP stdio test verified JSONL records and required fields for execute/explain success and execute rejection while audit logging was enabled. |
| AC-009 | Not verified | A clean-clone Compose startup and healthcheck were not run. The existing database container was left running. |
| AC-010 | Pass | README, design, security, demo, and this report cover architecture, controls, trade-offs, limitations, and evidence. |

## Manual Claude Desktop steps for AC-001

1. Follow [Claude Desktop setup](claude-desktop-setup.md), using the running PostgreSQL endpoint `127.0.0.1:5433`.
2. Fully quit and restart Claude Desktop.
3. Open DataBridge's tools list and confirm `list_tables`, `describe_table`, `get_schema_context`, `execute_query`, and `explain_query` appear.
4. Type: `List the tables and views available in the public schema.` Confirm the seeded tables are returned.
5. Type: `Describe the public.orders table, including its keys and indexes.` Confirm columns and key metadata are returned.
6. Type: `Show me the schema context for the database, including relationships.` Confirm table and relationship metadata is returned.
7. Type: `Show the first five customers by id with their names and email addresses. Use a stable order.` Confirm a bounded result is returned.
8. Type: `Show me the execution plan for SELECT id, name FROM public.customers WHERE id > 2.` Confirm the response includes a plan and `analyze: false`.
9. In the tool interface, directly call `execute_query` with `{"sql":"DROP TABLE public.customers"}`. Confirm an `isError` response with `QUERY_REJECTED` and `VAL-003`; confirm `public.customers` remains available with `list_tables`.

The automated MCP test does not substitute for these desktop checks. Record the Claude Desktop version and observed results after performing them.

## Real command tails

`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check.ps1` (with `TEMP` and `TMP` set to `.tmp\sys`):

```text
All checks passed!
Exit code: 0
64 files already formatted
Exit code: 0
Success: no issues found in 42 source files
Exit code: 0
522 passed, 29 deselected in 2.25s
Exit code: 0
> git status --short
?? scripts/coverage.ps1
Exit code: 0
```

`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\test-integration.ps1` (with `TEMP` and `TMP` set to `.tmp\sys`):

```text
29 passed, 522 deselected in 6.86s
```

`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\coverage.ps1` ran one full pytest suite with branch coverage, including unit, security, and integration tests:

```text
TOTAL 1182 99 322 32 90%
Required test coverage of 85% reached. Total coverage: 90.36%
551 passed in 12.18s
TOTAL 241 2 116 1 99.16%
```

The overall coverage was **90.36%**; the security package was **99.16%** (241 statements, 2 missed; 116 branches, 1 partial). The extra `coverage report --include=*/databridge/security/*` command used the same coverage data and did not run tests again.

`docker build -t databridge .`:

```text
#10 [6/6] RUN pip install --constraint constraints.txt . CACHED
#11 naming to docker.io/library/databridge:latest done
#11 unpacking to docker.io/library/databridge:latest done
#11 DONE 0.1s
```

## Outstanding evidence

- AC-001's manual Claude Desktop launch and tool calls remain to be performed.
- AC-009's fresh-clone Compose startup and healthcheck remain unverified.
- The GitHub Actions workflow was not run locally.
