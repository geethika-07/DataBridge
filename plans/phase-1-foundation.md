# Phase 1: Foundation and MCP Integration

**Goal:** a working stdio MCP server connected to a seeded PostgreSQL database exposing the three schema tools.
**Requirements:** FR-001, FR-002, FR-003, FR-009, FR-010, FR-011, NFR-001, NFR-006, SEC-003, SEC-011, SEC-015
**Depends on:** approved specs.

## Tasks

- [x] **T1.1 Tooling verification.** Create venv, install dependencies, verify versions and the real APIs of `mcp`, `sqlalchemy`, `psycopg`, `sqlglot`; adjust `pyproject.toml` ranges; confirm `ruff`, `mypy`, `pytest` run on the empty package. *DoD:* tooling commands run clean; versions recorded in `docs/decisions.md`; decisions D-2, D-3, D-6 resolved.
- [x] **T1.2 Config.** Implement `config.py` with pydantic-settings, defaults and range validation, secret redaction. *Tests:* defaults, overrides, invalid values, redaction. *DoD:* FR-009, SEC-011 tests green.
- [x] **T1.3 Database engine.** Engine factory, pool settings, session options (read-only default, timeouts, `application_name`), startup self-check that fails closed. *Depends:* T1.2. *Tests:* unit (option building), integration (self-check pass/fail with a privileged role).
- [ ] **T1.4 Seed database and roles.** `scripts/db/init/` SQL: roles per database-spec, seed schema and data; Compose volume mount enabled. *Depends:* T1.3 design. *DoD:* `docker compose up -d postgres` yields a seeded DB where `databridge_ro` can SELECT and cannot write (verified manually, then by test).
- [x] **T1.5 Schema inspector.** Implement `database/` inspector with allowed-schema filtering and the three output shapes. *Depends:* T1.3, T1.4. *Tests:* integration against seed DB.
- [x] **T1.6 MCP server skeleton.** `server.py` with lifecycle (engine start/stop), stderr-only logging, `main()` entry point. *Depends:* T1.2, T1.3. *Tests:* MCP protocol test: handshake and `tools/list`.
- [x] **T1.7 Schema tools.** Implement `list_tables`, `describe_table`, `get_schema_context` handlers and Pydantic schemas. *Depends:* T1.5, T1.6. *Tests:* unit + integration + MCP call.
- [ ] **T1.8 Claude Desktop smoke test.** Document the Claude Desktop config; verify the tools are listed and callable. *DoD:* short manual-test record in `docs/`.

## Acceptance criteria (phase gate)
1. AC-001 for the implemented tools; AC-002 passes on the seed DB.
2. `ruff check`, `ruff format --check`, `mypy src`, and `pytest -m "not security"` all pass (actual output recorded).
3. Server refuses to start when connected as a superuser or write-capable role.
4. No secrets in the repo; `.env.example` is current.
5. stdout contains only protocol frames.
6. Specs updated for any approved deviations.

**Out of scope:** SQL execution, validation, pagination, EXPLAIN, audit log.
**Gate:** review and approval before Phase 2.
