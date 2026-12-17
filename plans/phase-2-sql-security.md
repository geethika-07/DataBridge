# Phase 2: SQL Execution and Security

**Goal:** `execute_query` that is read-only, validated, time-bounded and size-bounded, with the layered defense proven by tests.
**Requirements:** FR-004, FR-005 (basic), SEC-001 to SEC-009, SEC-012, SEC-014, NFR-005, NFR-007
**Depends on:** Phase 1 approved.

## Tasks

- [x] **T2.1 Policy and rule model.** Define `ValidatedQuery`, `QueryRejected`, rule IDs `VAL-001`-`VAL-012`, and policy data (node allowlist, function allow/denylists, blocked relations) as data, not scattered conditionals. *Tests:* policy loading, denylist immutability.
- [x] **T2.2 Validator core.** Parse (postgres dialect), single-statement check, root-type check, whole-tree walk, fail-closed on unknown nodes. *Depends:* T2.1. *Tests:* table-driven accepted/rejected cases.
- [x] **T2.3 Function and relation policy.** Name normalization (quoting, case, qualification), function allow/deny checks, schema/relation restrictions, `SELECT INTO`, writable CTE and locking-clause detection. *Depends:* T2.2.
- [x] **T2.4 Attack corpus v1.** Create `tests/security/corpus/` and run it against the validator (groups ATK-1xx to ATK-7xx). *Depends:* T2.3. *DoD:* every corpus item has an expected verdict; all pass.
- [x] **T2.5 Read-only executor.** Transaction runner: `BEGIN READ ONLY`, `SET LOCAL` timeouts and `search_path`, execute, always `ROLLBACK`. *Depends:* T1.3, T1.4. *Tests:* integration, including connection-hygiene after errors.
- [x] **T2.6 Bounded fetch and result builder.** `page_size + 1` fetch, serialization rules, byte cap, cell truncation, `truncated` reporting. *Depends:* T2.5. *Tests:* unit + large-result integration (NFR-007).
- [x] **T2.7 `execute_query` tool.** Wire validator → executor → results; basic error mapping (full hints in Phase 3). *Depends:* T2.3, T2.6, T1.6.
- [x] **T2.8 Defense-in-depth verification.** Tests that bypass the validator and show L2/L3/L4 block writes and runaway queries independently (AC-005, AC-006). *Depends:* T2.5, T2.7.
- [x] **T2.9 Security review.** Self-review against `security-spec.md` checklists; list residual risks in `docs/`.

## Acceptance criteria (phase gate)
1. AC-004, AC-005, AC-006 pass with recorded command output.
2. Every prohibited construct in security-spec 3.3 has a failing-validation test with the correct rule ID.
3. `security/` coverage >= 95%.
4. Seeded tables verified unchanged after the attack suite.
5. No weakening of any rule to satisfy tests; deviations documented and approved.

**Out of scope:** `explain_query`, audit log, error hints, polished pagination.
**Gate:** security review and approval before Phase 3.
