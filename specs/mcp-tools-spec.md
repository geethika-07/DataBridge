# MCP Tools Specification

**Status:** Draft v0.1 | **Requirements:** FR-001-008, FR-011, SEC-001-015

## 1. Conventions

- Transport: MCP over stdio. Tools are registered with the MCP Python SDK; the exact registration API and structured-output support are verified against the installed SDK version in Phase 1 (do not assume).
- All inputs are validated with Pydantic models in `schemas/`; invalid input yields `INVALID_ARGUMENT`.
- Tool results are JSON objects. Success responses contain `"ok": true`; failures contain `"ok": false` and an `error` object (section 7). Failures are surfaced to the client as MCP tool errors (`isError`) carrying the same JSON body.
- Field names are `snake_case`; arrays have deterministic ordering (tables by name, columns by ordinal position).
- Every tool description is written for an LLM: it states purpose, limits and what to do next on common errors.
- Tool names and shapes are a public contract. Changes require a spec update first.

## 2. `list_tables` (FR-001, FR-011)

**Purpose:** discover which tables and views exist in allowed schemas.

**Input**
```json
{ "schema": "public (optional; must be an allowed schema)", "include_views": true }
```
**Output**
```json
{
  "ok": true,
  "schema_filter": "public",
  "tables": [
    { "schema": "public", "name": "customers", "type": "table", "comment": "…", "approx_row_count": 1200 }
  ],
  "count": 5
}
```
**Validation:** `schema`, if given, must be in `DATABRIDGE_ALLOWED_SCHEMAS`.
**Errors:** `INVALID_ARGUMENT`, `UNDEFINED_OBJECT` (unknown/disallowed schema), `DATABASE_UNAVAILABLE`.

## 3. `describe_table` (FR-002, SEC-015)

**Purpose:** full structure of one table or view.

**Input**
```json
{ "table": "orders", "schema": "public (optional, default first allowed schema)" }
```
**Output**
```json
{
  "ok": true,
  "schema": "public", "name": "orders", "type": "table", "comment": null,
  "columns": [
    { "name": "id", "type": "integer", "nullable": false, "default": "nextval(...)", "comment": null }
  ],
  "primary_key": ["id"],
  "foreign_keys": [
    { "name": "orders_customer_id_fkey", "columns": ["customer_id"],
      "references": { "schema": "public", "table": "customers", "columns": ["id"] } }
  ],
  "unique_constraints": [], "check_constraints": [],
  "indexes": [ { "name": "orders_pkey", "columns": ["id"], "unique": true } ]
}
```
**Validation:** identifiers are length-limited strings, passed to the Inspector as values, never interpolated.
**Errors:** `INVALID_ARGUMENT`, `UNDEFINED_OBJECT` (with `context.suggestions`: closest existing table names), `DATABASE_UNAVAILABLE`.

## 4. `get_schema_context` (FR-003)

**Purpose:** compact overview for the LLM to write correct SQL in one step.

**Input**
```json
{ "schema": "optional", "tables": ["optional subset"], "include_relationships": true }
```
**Output**
```json
{
  "ok": true,
  "dialect": "postgresql",
  "tables": [
    { "name": "orders", "columns": [ { "name": "id", "type": "integer", "pk": true },
                                     { "name": "customer_id", "type": "integer", "fk": "customers.id" } ] }
  ],
  "relationships": [ { "from": "orders.customer_id", "to": "customers.id" } ],
  "truncated": false
}
```
**Validation:** subset names must exist; output is bounded by `DATABRIDGE_MAX_RESPONSE_BYTES`; if exceeded, `truncated: true` plus a `note` instructing the caller to use `describe_table`.
**Errors:** `INVALID_ARGUMENT`, `UNDEFINED_OBJECT`, `DATABASE_UNAVAILABLE`.

## 5. `execute_query` (FR-004, FR-005, FR-006, FR-008)

**Purpose:** run one read-only SELECT and return a bounded page of rows.

**Input**
```json
{ "sql": "SELECT …", "page": 1, "page_size": 50 }
```
- `sql`: required, single statement, length <= `DATABRIDGE_MAX_QUERY_LENGTH`.
- `page`: integer >= 1 (default 1). `page_size`: integer >= 1, clamped to `DATABRIDGE_MAX_PAGE_SIZE` (default `DATABRIDGE_DEFAULT_PAGE_SIZE`).

**Output**
```json
{
  "ok": true,
  "columns": [ { "name": "id", "type": "integer" } ],
  "rows": [ [1, "Ada"], [2, "Grace"] ],
  "row_count": 2,
  "page": 1, "page_size": 50, "page_size_clamped": false,
  "has_more": false,
  "truncated": false, "truncation_reason": null,
  "duration_ms": 12,
  "notes": ["Pagination is offset-based; add ORDER BY for stable pages."]
}
```
- Rows are arrays aligned with `columns` (compact for LLM context). Values: JSON-native types; `numeric`/`decimal` as strings; timestamps ISO-8601; bytes as `"<bytes: N>"`-style markers; long values truncated with marker.
- `truncation_reason` in `{null, "response_size", "cell_size"}`.

**Validation order:** argument validation → L1 validator → execution under L2-L5.
**Errors:** `INVALID_ARGUMENT`, `QUERY_REJECTED`, `SYNTAX_ERROR`, `UNDEFINED_OBJECT`, `PERMISSION_DENIED`, `TIMEOUT`, `DATA_ERROR`, `DATABASE_UNAVAILABLE`, `INTERNAL_ERROR`.

## 6. `explain_query` (FR-007, SEC-010)

**Purpose:** show the PostgreSQL plan for a validated query **without executing it**.

**Input**
```json
{ "sql": "SELECT …", "verbose": false }
```
**Output**
```json
{
  "ok": true,
  "plan": { "…": "PostgreSQL EXPLAIN (FORMAT JSON) output" },
  "summary": {
    "total_cost": 123.4, "plan_rows": 1000,
    "node_types": ["Seq Scan", "Hash Join"],
    "seq_scans": ["public.orders"], "index_scans": []
  },
  "analyze": false,
  "duration_ms": 3
}
```
`summary` is derived mechanically from the JSON plan (no heuristics beyond node-type extraction). The plan is size-capped like any response.
**Validation:** same L1 pipeline as `execute_query`; user text beginning with `EXPLAIN` is rejected.
**Errors:** same set as `execute_query`.

## 7. Error envelope and categories

```json
{
  "ok": false,
  "error": {
    "category": "UNDEFINED_OBJECT",
    "message": "column \"emial\" does not exist",
    "sqlstate": "42703",
    "rule_id": null,
    "detail": null,
    "hint": "Did you mean \"email\"?",
    "context": { "object_type": "column", "relation": "public.users", "available_columns": ["id", "email", "created_at"] },
    "correlation_id": "c1f3…"
  }
}
```

| Category | When | Typical SQLSTATE / source | Hint behaviour |
|----------|------|---------------------------|----------------|
| `INVALID_ARGUMENT` | Bad tool input | Pydantic | Name the field and constraint |
| `QUERY_REJECTED` | Blocked by DataBridge validation | `rule_id` = `VAL-xxx` | Explain the rule and the allowed alternative |
| `SYNTAX_ERROR` | PostgreSQL cannot parse | `42601` | Include position when available |
| `UNDEFINED_OBJECT` | Table/column/function/schema missing or not visible | `42P01`, `42703`, `42883`, `3F000` | Closest names (edit distance) + available columns |
| `PERMISSION_DENIED` | Privilege problem | `42501` | State which object; suggest `list_tables` |
| `TIMEOUT` | Statement or lock timeout | `57014`, `55P03` | Suggest filters, `LIMIT`, `explain_query` |
| `DATA_ERROR` | Runtime data/type problems | class `22`, `42804`, `42846` | Echo message; suggest casts |
| `DATABASE_UNAVAILABLE` | Cannot connect / pool exhausted | class `08`, `53`, `57P` | Retry guidance |
| `INTERNAL_ERROR` | Unexpected server fault | none | Correlation ID only; details on stderr |

`QUERY_REJECTED` messages must not teach bypasses: they name the violated rule and the permitted shape, not which sibling syntax would be accepted.

## 8. Cross-cutting behavior

- **Audit (FR-008):** `execute_query` and `explain_query` always produce one audit record, including rejections and errors.
- **Redaction (NFR-009):** no secrets, URLs or stack traces in any response.
- **Idempotency:** all tools are read-only and idempotent; clients may safely retry.
- **Annotations:** tools should declare read-only behavior through MCP tool annotations if supported by the SDK version used.
