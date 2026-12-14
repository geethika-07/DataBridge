# DataBridge

**A secure, read-only Model Context Protocol (MCP) server that lets AI assistants such as Claude Desktop explore and query PostgreSQL databases.**

> **Status: specification phase.** The repository currently contains the project structure, specifications and implementation plans. No application functionality exists yet. See [`specs/implementation-plan.md`](specs/implementation-plan.md).

## What it will do

Ask your assistant things like *"Which tables are in my database?"*, *"Find users who registered in the last 30 days"* or *"Show me the execution plan for this query."* The assistant understands the request and writes the SQL; DataBridge provides the tools, context and guardrails:

| Tool | Purpose |
|------|---------|
| `list_tables` | Discover tables and views |
| `describe_table` | Columns, keys, constraints, indexes |
| `get_schema_context` | Compact schema and relationship overview for the model |
| `execute_query` | Validated, read-only, paginated SQL execution |
| `explain_query` | PostgreSQL execution plan (never `ANALYZE`) |

## Security approach: defense in depth

1. SQLGlot AST validation (allowlist-based, fail closed)
2. Least-privilege read-only database role
3. `READ ONLY` transactions, always rolled back
4. Server-side statement, lock and idle timeouts
5. Row, response-size and cell-size limits
6. Schema/catalog restrictions and a dangerous-function denylist

No single layer is trusted. Guarantees, limitations and assumptions are documented in [`specs/security-spec.md`](specs/security-spec.md).

## Tech stack
Python 3.12+, MCP Python SDK, PostgreSQL 16, SQLAlchemy, SQLGlot, Pytest, Docker Compose, Ruff, Mypy.

## Documentation

| Document | Contents |
|----------|----------|
| [`specs/requirements.md`](specs/requirements.md) | Objectives, requirements with IDs, acceptance criteria |
| [`specs/architecture.md`](specs/architecture.md) | System design, modules, data flow, decisions |
| [`specs/database-spec.md`](specs/database-spec.md) | Roles, connections, transactions, schema discovery |
| [`specs/security-spec.md`](specs/security-spec.md) | Threat model, validation rules, layers, limitations |
| [`specs/mcp-tools-spec.md`](specs/mcp-tools-spec.md) | Tool contracts and error categories |
| [`specs/testing-spec.md`](specs/testing-spec.md) | Test strategy and attack catalog |
| [`specs/implementation-plan.md`](specs/implementation-plan.md) | Phases, dependencies, open decisions |
| [`plans/`](plans/) | Per-phase task lists and gates |
| [`AGENTS.md`](AGENTS.md) | Rules for AI coding agents |

## Development approach
Spec-Driven Development: Requirements → Architecture → Plan → Task approval → Implementation → Testing → Review, with an explicit approval gate between phases.

## Setup (planned; becomes real in Phase 1)
```bash
cp .env.example .env          # set real passwords locally; never commit .env
docker compose up -d postgres
pip install -e ".[dev]"
```
Claude Desktop configuration will be documented in Phase 1 (T1.8).

## License
To be confirmed (see open decision D-7).
