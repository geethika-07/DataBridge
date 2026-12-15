"""MCP stdio contract tests (FR-010, FR-001-003, NFR-006, NFR-009)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import SecretStr

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_FR_010_NFR_006_mcp_stdio_tools_and_error_envelope(
    test_database_url: SecretStr,
) -> None:
    """The installed stdio server lists/calls schema tools and frames errors as JSON-RPC."""
    repo_root = Path(__file__).resolve().parents[2]
    executable = repo_root / ".venv" / "Scripts" / "databridge.exe"
    assert executable.is_file(), "Install the project to create the databridge console script."

    child_environment = os.environ.copy()
    child_environment["DATABRIDGE_DATABASE_URL"] = test_database_url.get_secret_value()
    child_environment["DATABRIDGE_ALLOWED_SCHEMAS"] = "public"
    server_parameters = StdioServerParameters(
        command=str(executable),
        args=[],
        env=child_environment,
        cwd=str(repo_root),
    )

    async def exercise_protocol() -> None:
        async with (
            stdio_client(server_parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            listed = await session.list_tools()
            by_name = {tool.name: tool for tool in listed.tools}
            assert set(by_name) == {"list_tables", "describe_table", "get_schema_context"}
            for tool in by_name.values():
                assert tool.annotations is not None
                assert tool.annotations.readOnlyHint is True
                assert tool.annotations.destructiveHint is False
                assert tool.annotations.idempotentHint is True

            tables = await session.call_tool("list_tables", {})
            assert not tables.isError
            assert tables.structuredContent is not None
            assert tables.structuredContent["ok"] is True
            assert '"ok":true' in "".join(
                block.text for block in tables.content if block.type == "text"
            ).replace(" ", "")

            description = await session.call_tool("describe_table", {"table": "orders"})
            assert not description.isError
            assert description.structuredContent is not None
            assert description.structuredContent["schema"] == "public"
            assert '"name":"orders"' in "".join(
                block.text for block in description.content if block.type == "text"
            ).replace(" ", "")

            context = await session.call_tool("get_schema_context", {})
            assert not context.isError
            assert context.structuredContent is not None
            assert "orders" in "".join(
                block.text for block in context.content if block.type == "text"
            )

            failure = await session.call_tool("describe_table", {"table": "custmers"})
            assert failure.isError is True
            error_text = "".join(block.text for block in failure.content if block.type == "text")
            assert error_text, repr(failure)
            assert error_text.startswith("{"), repr(failure)
            body = json.loads(error_text)
            assert body == failure.structuredContent
            assert body["ok"] is False
            assert body["error"]["category"] == "UNDEFINED_OBJECT"
            assert "customers" in body["error"]["context"]["suggestions"]

            disallowed = await session.call_tool("list_tables", {"schema": "pg_catalog"})
            assert disallowed.isError is True
            denied_body = json.loads(
                "".join(block.text for block in disallowed.content if block.type == "text")
            )
            assert denied_body["error"]["category"] == "UNDEFINED_OBJECT"

    asyncio.run(exercise_protocol())
