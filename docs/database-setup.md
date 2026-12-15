# Local PostgreSQL setup

These steps use PowerShell and only start the `postgres` service. The read-only
role and deterministic demo data are initialized on the first database volume
creation. Docker Compose reads `.env` for interpolation; do not commit that file.

## Configure and start

```powershell
Copy-Item .env.example .env
notepad .env
```

Replace the `CHANGE_ME` values for `POSTGRES_ADMIN_PASSWORD` and
`DATABRIDGE_DB_PASSWORD` with local secrets. Then start PostgreSQL:

```powershell
docker compose up -d postgres
docker compose ps postgres
docker compose logs postgres
```

The init scripts run only when PostgreSQL creates a fresh data directory. To
discard the local database volume and recreate the seeded database:

```powershell
docker compose down -v
docker compose up -d postgres
docker compose ps postgres
```

`docker compose down -v` permanently removes the local Compose database volume.

`POSTGRES_PORT` controls the host port published for PostgreSQL. The Compose
default is `5432`; if `.env` sets `POSTGRES_PORT=5433`, connect through
`127.0.0.1:5433` and keep the integration-test URLs aligned with that port.

## Configure integration-test URLs

The following prompts accept the two passwords without displaying them. They
URL-encode reserved characters before building the connection URLs. The values
are kept only in this PowerShell process and are not written to files.

```powershell
$runtimeSecret = Read-Host 'DATABRIDGE_DB_PASSWORD from .env' -AsSecureString
$adminSecret = Read-Host 'POSTGRES_ADMIN_PASSWORD from .env' -AsSecureString
$runtimePassword = [System.Net.NetworkCredential]::new('', $runtimeSecret).Password
$adminPassword = [System.Net.NetworkCredential]::new('', $adminSecret).Password
$runtimePassword = [uri]::EscapeDataString($runtimePassword)
$adminPassword = [uri]::EscapeDataString($adminPassword)
$env:DATABRIDGE_TEST_DATABASE_URL = "postgresql+psycopg://databridge_ro:$runtimePassword@127.0.0.1:5432/databridge_dev"
$env:DATABRIDGE_TEST_ADMIN_DATABASE_URL = "postgresql+psycopg://databridge_admin:$adminPassword@127.0.0.1:5432/databridge_dev"
Remove-Variable runtimeSecret, adminSecret, runtimePassword, adminPassword
```

If `.env` uses a non-default database name or published port, change the final
URL components to match `POSTGRES_DB` and `POSTGRES_PORT`. To run the database
integration checks after setup:

```powershell
.venv\Scripts\python.exe -m pytest -m integration -v
```

Integration tests skip with a message when `DATABRIDGE_TEST_DATABASE_URL` is
unset. The privileged-role test also requires
`DATABRIDGE_TEST_ADMIN_DATABASE_URL`.
