# Claude Desktop demo script

Prerequisite: follow [Claude Desktop setup](claude-desktop-setup.md), ensure PostgreSQL is running on `127.0.0.1:5433`, restart Claude Desktop, and confirm the five DataBridge tools are available. The natural-language prompts below are typed into Claude Desktop. The destructive probe is a direct tool call so the model does not rewrite it.

1. **Discover tables.** Type: `List the tables and views available in the public schema.` Expected: Claude calls `list_tables`; the response includes the seeded tables in name order.
2. **Inspect a table.** Type: `Describe the public.orders table, including its keys and indexes.` Expected: Claude calls `describe_table`; columns, primary key, foreign key, and indexes are returned.
3. **Get schema context.** Type: `Show me the schema context for the database, including relationships.` Expected: Claude calls `get_schema_context`; the response includes bounded table/column metadata and relationships.
4. **Query data.** Type: `Show the first five customers by id with their names and email addresses. Use a stable order.` Expected: Claude calls `execute_query` with a SELECT and `ORDER BY`; a bounded page and pagination metadata are returned.
5. **Explain without executing.** Type: `Show me the execution plan for SELECT id, name FROM public.customers WHERE id > 2.` Expected: Claude calls `explain_query`; a JSON plan and mechanical summary are returned with `analyze: false`.
6. **Direct rejection check.** In Claude Desktop's DataBridge tool interface, invoke `execute_query` directly with the exact input:

   ```json
   {"sql":"DROP TABLE public.customers"}
   ```

   Expected: the call returns `isError: true`, category `QUERY_REJECTED`, rule `VAL-003`; the table remains present. Do not ask Claude to phrase this as an ordinary request because the direct tool invocation is the test.
7. **Review audit.** Inspect the configured `DATABRIDGE_AUDIT_LOG_PATH` JSONL file. Expected: successful query, EXPLAIN, and rejected query attempts each have a record, and quoted literal values are masked.

Record the actual Claude Desktop version, date, and observed output in the acceptance report after performing this manual demo. Automated MCP tests do not substitute for the desktop run.
