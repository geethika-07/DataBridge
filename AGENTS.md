# AGENTS.md: Instructions for AI Coding Agents

This file is binding for Codex, Claude Code and any other coding agent working in this repository. Humans should follow it too.

## 1. Project in one paragraph
DataBridge is a secure, read-only MCP server (stdio) that lets AI assistants explore and query PostgreSQL. Backend, database and security engineering only. No frontend, dashboards, ML or analytics. The specs in `specs/` are the source of truth.

## 2. Workflow (Spec-Driven Development)
`Requirements → Architecture → Implementation Plan → Task Approval → Implementation → Testing → Review`

1. **Read first.** Before any task, read the relevant specs: `specs/requirements.md`, `architecture.md`, and the spec for the area you touch (`database-spec`, `security-spec`, `mcp-tools-spec`, `testing-spec`), plus the current `plans/phase-N-*.md`.
2. **One task at a time.** Work on a single task ID from `plans/` (e.g. `T2.3`). Do not bundle tasks. Do not start work on a later phase until the project owner has approved the previous phase gate.
3. **Confirm scope.** State which task and requirement IDs you are implementing and what the definition of done is, before writing code.
4. **Tests alongside code.** Write tests with the implementation, not later.
5. **Verify.** Run the relevant checks (section 6) and report the real results.
6. **Review.** Re-read your diff for correctness, security and spec conformity. Update the plan checkboxes.

## 3. Rules

**Specs and architecture**
- Follow the approved architecture and module boundaries (`architecture.md` section 4). Respect the dependency rules, in particular: `security/` never imports `database/` or `execution/`.
- **Never silently change requirements or architecture.** If implementation reveals a needed change, stop, explain it, and propose a spec edit. Change the spec first (after approval), then the code.
- If specs conflict, are ambiguous or are silent on something important, **ask for clarification**; do not guess.
- When an approved design change occurs, update every affected spec and the traceability table in the same change.

**Security (highest priority)**
- **Never weaken a security check to make a test pass.** Fix the code or the test's expectation if it is wrong, or escalate. Do not delete or skip security tests, loosen allowlists, or widen privileges for convenience.
- Never hardcode credentials, tokens, connection strings or passwords. Configuration comes from environment variables; `.env` is never committed; `.env.example` holds placeholders only.
- Never build SQL by string-formatting external input. Use bound parameters or SQLAlchemy constructs.
- Never log secrets. Never write to stdout in server code (stdout is the MCP protocol channel); use stderr or the audit log.
- Fail closed: unknown or unsupported input is rejected.
- Do not add write capabilities, new MCP tools, or new transports without an approved spec change.
- Perform a security review of every change that touches `security/`, `execution/`, `database/` or configuration, and mention the implications in your summary.

**Code quality**
- Python 3.12+, full type hints (`mypy --strict` clean), docstrings on public modules/classes/functions explaining intent and which requirement IDs they satisfy.
- Clean, modular code: small functions, single responsibility, no circular imports, no dead code, no speculative features.
- Prefer explicit, boring solutions over clever ones. Avoid over-engineering.
- Do not invent package APIs. If unsure how a library works, read its installed source or documentation, and say so.
- Keep dependencies minimal; adding one requires justification and a spec note.

**Honesty and communication**
- **Do not claim tests passed unless you executed them** in this session and saw the output. State exactly which commands you ran and the result. If you could not run something (for example, no database available), say so plainly.
- Explain important technical decisions and trade-offs in your response and, if lasting, in `docs/decisions.md`.
- Report anything you did not finish, anything you are unsure about, and any risk you noticed.

## 4. Repository map
```
specs/     requirements, architecture, database, security, MCP tools, testing, implementation plan
plans/     phase task lists with acceptance criteria
src/databridge/
  server.py     MCP bootstrap only
  config.py     typed env configuration
  database/     engine, pool, schema inspector
  tools/        thin MCP handlers
  security/     SQLGlot validator and policy (no DB access)
  execution/    read-only executor, pagination, results, explain, error mapping
  schemas/      Pydantic models (inputs, outputs, errors)
  audit/        JSON-lines audit logging
tests/unit | integration | security | conftest.py
scripts/   DB init/seed and helper scripts
docs/      design notes, decisions, acceptance report
```

## 5. Conventions
- Requirement traceability: cite IDs (`FR-004`, `SEC-009`, `VAL-005`, `ATK-301`) in docstrings and test names/markers.
- Test markers: `unit`, `integration`, `security`, `mcp`.
- Commit messages: imperative, reference the task ID (`T2.3: reject writable CTEs`).
- One logical change per commit; no unrelated reformatting.

## 6. Commands (available once Phase 1 T1.1 sets up the environment)
```bash
pip install -e ".[dev]"                # install
ruff check . && ruff format --check .  # lint and format
mypy src                               # types
pytest -m "not integration"            # fast tests
docker compose up -d postgres          # database for integration tests
pytest                                 # everything (needs DATABRIDGE_TEST_DATABASE_URL)
pytest -m security                     # security suite
pytest --cov=databridge                # coverage
```
Do not run `docker compose up` for the `server` profile or modify the local database outside the documented flows without being asked.

## 7. Definition of done (every task)
- [ ] Implements exactly the task's scope and cites requirement IDs.
- [ ] Tests written and passing (output seen).
- [ ] Lint, format and type checks pass.
- [ ] Security implications reviewed and noted.
- [ ] Specs/plans/traceability updated if anything changed.
- [ ] No secrets, no stdout writes, no weakened checks.
- [ ] Summary lists commands run, results, decisions, and open questions.
