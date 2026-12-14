# Implementation Plan

**Status:** Draft v0.1 | Detailed task lists live in [`plans/`](../plans/).

## 1. Workflow

```
Requirements → Architecture → Implementation Plan → Task Approval → Implementation → Testing → Review
```

- Specs are the source of truth. Code follows specs; if reality demands a change, update the spec first (with approval), then the code.
- Work is done one independently testable task at a time. Each task has an ID, requirement references, dependencies and a definition of done.
- **Phase gates:** a phase ends with a review against its acceptance criteria. The next phase does not start until the gate is explicitly approved by the project owner.
- Estimated total: 3-4 weeks part-time.

## 2. Phase overview

| Phase | Name | Goal | Est. | Plan file |
|-------|------|------|------|-----------|
| 1 | Foundation and MCP integration | Working MCP server over stdio talking to PostgreSQL with schema tools | ~1 week | [phase-1](../plans/phase-1-foundation.md) |
| 2 | SQL execution and security | Validated, read-only, bounded `execute_query` with layered security | ~1.5 weeks | [phase-2](../plans/phase-2-sql-security.md) |
| 3 | Advanced functionality | Pagination polish, structured errors and hints, `explain_query`, audit log | ~0.5-1 week | [phase-3](../plans/phase-3-advanced-features.md) |
| 4 | Testing, documentation, deployment | Full attack suite, protocol tests, Compose polish, Claude Desktop demo, docs | ~1 week | [phase-4](../plans/phase-4-testing-deployment.md) |

## 3. Task dependency graph (summary)

```
P1: T1.1 scaffold/tooling ─► T1.2 config ─► T1.3 db engine ─► T1.4 seed DB + roles ─► T1.5 schema inspector
                                  └──────────► T1.6 MCP server skeleton ─► T1.7 schema tools ─► T1.8 Claude Desktop smoke test
P2: T2.1 policy & rule IDs ─► T2.2 validator core ─► T2.3 function/relation policy ─► T2.4 attack corpus v1
    T1.3/T1.4 ─► T2.5 read-only executor (txn + timeouts) ─► T2.6 bounded fetch & result builder ─► T2.7 execute_query tool
    T2.4 + T2.7 ─► T2.8 defense-in-depth tests (validator bypassed)
P3: T2.6 ─► T3.1 pagination ; T2.7 ─► T3.2 error mapper + hints ; T2.2 + T2.5 ─► T3.3 explain_query ; T2.7 ─► T3.4 audit log
P4: all ─► T4.1 full attack suite ─► T4.2 MCP protocol tests ─► T4.3 Compose polish ─► T4.4 Claude Desktop demo ─► T4.5 docs/design doc ─► T4.6 release review
```

## 4. Phase completion criteria (summary)

| Phase | Done when |
|-------|-----------|
| 1 | AC-001 (tools listed from Claude Desktop, schema tools only), AC-002; lint, types and unit/integration tests green; startup role self-check works. |
| 2 | AC-004, AC-005, AC-006 pass; `execute_query` bounded and read-only; security package coverage >= 95%. |
| 3 | AC-003, AC-007, AC-008 pass; all error categories exercised by tests; stdout stays protocol-clean. |
| 4 | AC-001 through AC-010 pass with recorded evidence; docs complete; demo recorded. |

## 5. Open decisions requiring approval

| ID | Decision | Recommendation |
|----|----------|----------------|
| D-1 | Function policy: allowlist-first vs denylist-only | Allowlist-first plus non-overridable denylist (as written in security-spec) |
| D-2 | Async SQLAlchemy engine (AD-007) vs sync engine in a threadpool | Async with psycopg 3; verify against the MCP SDK's handler model in T1.3/T1.6 |
| D-3 | Exact MCP SDK API: low-level server vs the SDK's higher-level helper, and structured output vs JSON text content | Decide in T1.6 after reading the installed SDK's documentation |
| D-4 | Pagination consistency: plain offset vs `REPEATABLE READ` snapshot per page | Offset with documented caveat in v1 |
| D-5 | Schema metadata caching | No cache in v1 |
| D-6 | Dependency pinning policy (lock file / constraints) | Commit exact pins after T1.1 verification; pin SQLGlot exactly |
| D-7 | License | MIT unless you prefer otherwise |
| D-8 | CI (GitHub Actions) in Phase 4 | Yes, lint + types + unit + integration with a Postgres service |
