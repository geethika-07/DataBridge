# DataBridge

DataBridge is a read-only PostgreSQL MCP server for AI assistants. It provides five tools for schema discovery, bounded query execution, and query planning. The model supplies SQL; DataBridge validates it and PostgreSQL remains the final authority for privileges and transaction safety.

## Architecture

```mermaid
flowchart LR
    C[MCP client / Claude Desktop] <-->|stdio JSON-RPC| S[DataBridge tools]
    S --> V[SQLGlot AST validation]
    V --> E[Read-only execution and limits]
    E <-->|read-only SQL| P[(PostgreSQL 16)]
    S --> A[JSONL audit file]
    M[Environment configuration] --> S
```

## Windows PowerShell quickstart

Requirements: Python 3.12 or 3.13, Docker Desktop, and PostgreSQL. The documented local host port is **5433**.

```powershell
Set-Location C:\dev\DataBridge
Copy-Item .env.example .env
notepad .env
```

In `.env`, set strong local values for both database passwords and set `POSTGRES_PORT=5433`. Keep `.env` private; do not commit it. Then start only the PostgreSQL service and install DataBridge:

```powershell
docker compose up -d postgres
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --constraint constraints.txt -e ".[dev]"
```

The database init scripts create the least-privilege runtime role and seed the sample schema. To connect Claude Desktop, follow [the Windows setup instructions](docs/claude-desktop-setup.md). They use `127.0.0.1:5433` and the installed `databridge.exe` entry point.

To run checks and PostgreSQL integration tests:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\test-integration.ps1
.\.venv\Scripts\python.exe -m pytest -m security --cov=databridge.security --cov-branch
```

For subprocess MCP coverage to include the spawned server, set `COVERAGE_PROCESS_START` to the repository `pyproject.toml` before the overall coverage command; clear it afterward:

```powershell
$env:COVERAGE_PROCESS_START = (Resolve-Path .\pyproject.toml).Path
try {
    .\.venv\Scripts\python.exe -m pytest --cov=databridge --cov-branch --cov-report=term --cov-fail-under=85
}
finally {
    Remove-Item Env:COVERAGE_PROCESS_START -ErrorAction SilentlyContinue
}
```

## Tools

| Tool | Purpose |
|---|---|
| `list_tables` | List tables and views in configured schemas. |
| `describe_table` | Return columns, keys, constraints, indexes, and comments. |
| `get_schema_context` | Return a bounded schema and relationship overview. |
| `execute_query` | Validate and run one read-only query with bounded, offset-paginated results. |
| `explain_query` | Return a JSON query plan without `ANALYZE` or query execution. |

## Security layers

| Layer | Control | Purpose |
|---|---|---|
| L1 | SQLGlot AST allowlist and function/relation policy | Reject unsafe or unclassified SQL before execution. |
| L2 | Least-privilege `databridge_ro` role | Prevent writes and restrict readable objects. |
| L3 | Explicit `READ ONLY` transaction, rolled back | Independent database enforcement on each request. |
| L4 | PostgreSQL statement, lock, and idle transaction timeouts | Bound database work. |
| L5 | Bounded fetch, page limit, cell/response size caps | Bound returned data and server-side fetching. |
| L6 | Allowed-schema policy and fixed search path | Restrict visible/queryable schemas and catalogs. |

See [Security](docs/security.md) and the [security review](docs/security-review.md) for guarantees and evidence.

## Docker image

Build and verify the stdio server image without starting a containerized database:

```powershell
docker build -t databridge .
docker run --rm --entrypoint python databridge -c "import databridge, sqlglot; assert sqlglot.__version__ == '30.40.0'"
```

The image is non-root and uses pinned `constraints.txt`. To attach the stdio server to a client, use `databridge` as the MCP command or run `docker compose --profile server run --rm -i databridge` from a configured project directory. The Compose server profile connects to the Compose network; it is not an HTTP service.

## Limitations

DataBridge is PostgreSQL-only and uses a single-user trust model. It does not authenticate individual model users, mask columns, or prevent prompt injection from data the database role can read. Offset pages may shift without a stable `ORDER BY`. PostgreSQL can still spend resources on allowed queries until its timeout cancels them. Review [Security](docs/security.md) and [Design](docs/design.md) before exposing the server beyond a trusted local environment.

## License

MIT. See [LICENSE](LICENSE).
