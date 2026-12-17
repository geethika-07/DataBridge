# Claude Desktop setup (Windows)

1. From `C:\dev\DataBridge`, install DataBridge into the repository virtual
   environment with `C:\dev\DataBridge\.venv\Scripts\python.exe -m pip install -e ".[dev]"`.
   The console entry point is `C:\dev\DataBridge\.venv\Scripts\databridge.exe`.
2. Open `%APPDATA%\Claude\claude_desktop_config.json`. Create the file if it
   does not exist, and add this server entry inside its top-level
   `mcpServers` object:

   ```json
   {
     "mcpServers": {
       "databridge": {
         "command": "C:\\dev\\DataBridge\\.venv\\Scripts\\databridge.exe",
         "args": [],
         "env": {
           "DATABRIDGE_DATABASE_URL": "postgresql+psycopg://databridge_ro:YOUR_PASSWORD@127.0.0.1:5433/databridge_dev",
           "DATABRIDGE_ALLOWED_SCHEMAS": "public"
         }
       }
     }
   }
   ```

   Replace `YOUR_PASSWORD` locally. URL-encode reserved characters in the
   password. This placeholder is not a usable credential. Keep any existing
   `mcpServers` entries when editing the file.
3. Confirm PostgreSQL is already running and that `.env` uses
   `POSTGRES_PORT=5433`. The example above assumes that host port and database
   name; adjust the URL if your local `.env` differs.
4. Save the config and fully quit and restart Claude Desktop so it reloads the
   server definition.
5. In Claude, open the tools list for DataBridge and perform this manual smoke
   checklist:

   - Confirm `list_tables`, `describe_table`, `get_schema_context`,
     `execute_query`, and `explain_query` appear.
   - Call `list_tables` and confirm it lists the seeded `public` tables.
   - Call `describe_table` with `orders` and confirm it returns columns and keys.
   - Call `get_schema_context` and confirm it includes table columns and relationships.
   - Call `describe_table` with a misspelled table name and confirm a structured
     `UNDEFINED_OBJECT` error suggests `customers`.
   - Call `explain_query` with a simple SELECT and confirm the result says
     `analyze: false`.

For the complete scripted demo, including a direct `DROP TABLE` tool call that
must be rejected, see [demo-script.md](demo-script.md).

The automated protocol test covers the same handshake and tool calls through
the MCP SDK. The Claude Desktop checklist still needs to be completed manually
on the target desktop installation.
