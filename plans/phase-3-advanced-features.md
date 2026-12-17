# Phase 3: Advanced Functionality

**Goal:** make the server genuinely useful to an LLM: reliable pagination, rich structured errors, query plans and an audit trail.
**Requirements:** FR-005, FR-006, FR-007, FR-008, SEC-010, SEC-013, NFR-003, NFR-009
**Depends on:** Phase 2 approved.

## Tasks

- [x] **T3.1 Pagination.** Stateless page/page_size over the validated statement, clamping, `has_more`, documented ordering caveat. *Depends:* T2.6. *Tests:* boundaries, empty, beyond-end, clamp. Verified by `scripts/test-integration.ps1` (empty and beyond-end cases) and existing clamp/bounded-fetch tests.
- [ ] **T3.2 Error mapper and hints.** SQLSTATE to category table; closest-name suggestions for missing tables/columns using schema metadata; context fields; correlation IDs; redaction. *Depends:* T2.7, T1.5. *Tests:* one per category against real PostgreSQL errors.
- [ ] **T3.3 `explain_query`.** Server-built `EXPLAIN (FORMAT JSON)`, never ANALYZE; plan summarizer; size cap. *Depends:* T2.2, T2.5. *Tests:* ATK-9xx, non-execution proof, summarizer fixtures.
- [ ] **T3.4 Audit logging.** JSON-lines logger: timestamp, tool, query text, status, category/rule ID, duration, row count, correlation ID; rejections included; file path from config; logs never on stdout. *Depends:* T2.7. *Tests:* format, rejection records, no secrets.
- [ ] **T3.5 Tool descriptions and output polish.** LLM-oriented tool descriptions and notes; deterministic ordering; snapshot tests (NFR-003).

## Acceptance criteria (phase gate)
1. AC-003, AC-007, AC-008 pass.
2. Each error category in mcp-tools-spec section 7 is produced and tested.
3. `explain_query` provably does not execute the statement.
4. stdout remains protocol-clean with audit logging enabled.
5. Specs reflect any approved changes.

**Out of scope:** schema caching, new tools, HTTP transport.
**Gate:** review and approval before Phase 4.
