# Phase 4: Testing, Documentation and Deployment

**Goal:** a portfolio-ready, reproducible release with evidence for every claim.
**Requirements:** NFR-004, NFR-005, NFR-008, AC-001 to AC-010
**Depends on:** Phase 3 approved.

## Tasks

- [ ] **T4.1 Complete attack suite.** Extend corpus to all ATK groups; run at all three levels; add property/fuzz-style invariance tests (comments, whitespace, case). *DoD:* every spec'd prohibited construct covered.
- [x] **T4.2 MCP protocol tests.** Subprocess stdio client tests: handshake, tools/list, call success/error paths, stdout hygiene. *Depends:* T4.1 not required; can run in parallel. Verified by `test_FR_010_NFR_006_mcp_stdio_tools_and_error_envelope`, including audit-enabled calls and JSONL records.
- [ ] **T4.3 Docker and Compose polish.** Verify clean-clone flow, healthchecks, non-root image, documented `docker compose` commands for the database and the server profile. Optional: CI workflow (D-8).
- [ ] **T4.4 Claude Desktop integration and demo.** Final config instructions; scripted demo from `testing-spec` section 9; record the demo.
- [x] **T4.5 Documentation.** README (quickstart, architecture diagram of our own), `docs/design.md` (why SQLGlot, why layered security, why stdio), `docs/security.md` (guarantees and limitations), `docs/acceptance-report.md` with real command output. Claude Desktop and clean Compose execution remain explicitly unverified.
- [ ] **T4.6 Release review.** Full checklist: coverage gates, lint/type clean, secrets scan, spec/code consistency, residual-risk list. Tag `v0.1.0`.

## Progress notes

- T4.1 remains open: the full rejection corpus ran through MCP and validator tests, but the entire corpus was not rerun at the database-bypass layer.
- T4.3 remains open: the Docker image built and imported successfully; clean-clone Compose startup and its healthcheck were not run.
- T4.4 remains open pending the manual Claude Desktop demo in `docs/demo-script.md`.
- T4.6 remains open: overall/security coverage and checks passed, but a complete release review and tag were not performed.

## Acceptance criteria (phase gate)
1. AC-001 to AC-010 all pass, each with recorded evidence.
2. Coverage: `security/` >= 95%, overall >= 85%.
3. A new machine can follow the README to a working demo.
4. Docs match the code; limitations are stated plainly.

**Out of scope:** new features. Anything discovered goes to a backlog in `docs/`.
