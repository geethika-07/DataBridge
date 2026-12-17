# Phase 4 acceptance evidence

Run date: 2026-12-17. This report records checks actually run in this workspace. PostgreSQL integration tests connected to the already-running local database at `127.0.0.1:5433` through the documented integration script. No Docker Compose lifecycle command was run. The existing `test_AC_005_validator_bypass_is_blocked_by_read_only_role` test applies an idempotent `REVOKE EXECUTE` on `pg_catalog.set_config(text,text,boolean)` from `PUBLIC`; that ACL hardening remains in place after the tests. The Docker image build/import check did not connect to PostgreSQL.

## AC-001 to AC-010

| Criterion | Result | Evidence |
|---|---|---|
| AC-001 | Automated pass; desktop run pending | `test_FR_010_NFR_006_mcp_stdio_tools_and_error_envelope` completed MCP handshake, discovered five tools, and called success/error paths. A manual Claude Desktop launch has not been performed. |
| AC-002 | Pass | `scripts/test-integration.ps1`: schema integration tests for list, describe, allowed-schema filtering, missing-table suggestions, and schema context passed. |
| AC-003 | Pass | `scripts/test-integration.ps1`: ordered pagination, empty and beyond-end pages, clamp reporting, bounded fetch, cell and response truncation tests passed. |
| AC-004 | Pass | `test_AC_004_mcp_corpus_rejections_leave_seed_counts_unchanged` rejected all 328 corpus entries marked `reject` through MCP and confirmed seeded table counts were unchanged. No rejection case was accepted. The 51 `accept` entries are positive controls, not rejection attempts. |
| AC-005 | Pass | Integration suite passed read-only-role and read-only-transaction bypass tests, including direct COPY PROGRAM denial and privileged-role write rejection. |
| AC-006 | Pass | `test_AC_006_statement_timeout_cancels_query_and_pool_connection_is_clean` passed. |
| AC-007 | Pass | `test_AC_007_explain_plans_expensive_query_without_running_it` returned a plan promptly for a query that would exceed execution time; MCP EXPLAIN call also passed with `analyze: false`. |
| AC-008 | Pass | MCP test wrote JSONL records for execute and explain success and execute rejection, checked required fields, and ran through stdio with audit enabled. Audit writer unit test also checked literal masking and JSONL format. |
| AC-009 | Not verified | No clean-clone Compose startup was run. The already-running PostgreSQL service was left untouched. The Docker image build and import check passed, but they do not prove a clean Compose database setup. |
| AC-010 | Pass | README, design, security, demo, and this report describe the architecture, controls, trade-offs, limitations, and acceptance evidence. |

## Exact command results

`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check.ps1`:

```text
ruff check .: All checks passed! (exit 0)
ruff format --check .: 63 files already formatted (exit 0)
mypy src tests: Success: no issues found in 42 source files (exit 0)
pytest -q -m "not integration": 522 passed, 29 deselected (exit 0)
```

`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\test-integration.ps1`:

```text
29 passed, 522 deselected in 9.14s (exit 0)
```

Security package coverage:

```text
pytest -m security --cov=databridge.security --cov-branch --cov-report=term --cov-fail-under=95
419 passed, 17 skipped, 115 deselected
TOTAL security package: 99.16%; required 95% reached
```

Overall coverage used `COVERAGE_PROCESS_START=pyproject.toml` so the spawned stdio server is included:

```text
pytest --cov=databridge --cov-branch --cov-report=term --cov-fail-under=85
551 passed
TOTAL: 90.36%; required 85% reached
```

The GitHub Actions workflow was created but not run locally, as requested.

Docker verification:

```text
docker run --rm -v C:\dev\DataBridge:/work -w /work python:3.12-slim sh -c "python -m pip install --no-cache-dir '.[dev]' hatchling && python -m pip freeze > constraints.txt": exit 0
docker build -t databridge .: exit 0; BuildKit reported #11 DONE and tagged databridge:latest
docker run --rm --entrypoint python databridge -c "import databridge, sqlglot; assert sqlglot.__version__ == '30.40.0'": exit 0
```

## Manual step

Complete [the Claude Desktop demo](demo-script.md) on the target desktop installation. The MCP subprocess tests do not prove the locally installed Claude Desktop client loads the configuration or presents all tools. Record the observed client version and result after that run.
