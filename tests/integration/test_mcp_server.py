"""MCP stdio contract tests (FR-010, FR-001-003, NFR-006, NFR-009)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import SecretStr

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def _server_parameters(
    test_database_url: SecretStr, audit_log_path: Path | None = None
) -> StdioServerParameters:
    """Build an isolated stdio process environment without printing its database URL."""
    repo_root = Path(__file__).resolve().parents[2]
    child_environment = os.environ.copy()
    source_root = str(repo_root / "src")
    existing_pythonpath = child_environment.get("PYTHONPATH")
    child_environment["PYTHONPATH"] = (
        source_root
        if not existing_pythonpath
        else os.pathsep.join((source_root, existing_pythonpath))
    )
    child_environment["DATABRIDGE_DATABASE_URL"] = test_database_url.get_secret_value()
    child_environment["DATABRIDGE_ALLOWED_SCHEMAS"] = "public"
    if audit_log_path is not None:
        child_environment["DATABRIDGE_AUDIT_LOG_PATH"] = str(audit_log_path)
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "databridge.server"],
        env=child_environment,
        cwd=str(repo_root),
    )


def test_FR_010_NFR_006_mcp_stdio_tools_and_error_envelope(
    test_database_url: SecretStr,
    tmp_path: Path,
) -> None:
    """The installed stdio server lists/calls schema tools and frames errors as JSON-RPC."""
    audit_path = tmp_path / "logs" / "protocol-audit.jsonl"
    server_parameters = _server_parameters(test_database_url, audit_path)

    async def exercise_protocol() -> None:
        async with (
            stdio_client(server_parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            listed = await session.list_tools()
            by_name = {tool.name: tool for tool in listed.tools}
            assert set(by_name) == {
                "list_tables",
                "describe_table",
                "get_schema_context",
                "execute_query",
                "explain_query",
            }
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

            rejected = await session.call_tool(
                "execute_query",
                {"sql": "DROP TABLE customers"},
            )
            assert rejected.isError is True
            rejected_text = "".join(
                block.text for block in rejected.content if block.type == "text"
            )
            rejected_body = json.loads(rejected_text)
            assert rejected_body["error"]["category"] == "QUERY_REJECTED"
            assert rejected_body["error"]["rule_id"] == "VAL-003"

            queried = await session.call_tool(
                "execute_query",
                {"sql": "SELECT id FROM public.customers ORDER BY id", "page": 1, "page_size": 2},
            )
            assert queried.isError is not True
            assert queried.structuredContent is not None
            assert queried.structuredContent["rows"] == [[1], [2]]
            assert queried.structuredContent["has_more"] is True

            explained = await session.call_tool(
                "explain_query", {"sql": "SELECT id FROM public.customers", "verbose": False}
            )
            assert explained.isError is False
            assert explained.structuredContent is not None
            assert explained.structuredContent["analyze"] is False
            assert "summary" in explained.structuredContent

    asyncio.run(exercise_protocol())
    audit_records = [
        json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()
    ]
    query_records = [
        record for record in audit_records if record["tool"] in {"execute_query", "explain_query"}
    ]
    assert {record["tool"] for record in query_records} == {"execute_query", "explain_query"}
    assert {record["status"] for record in query_records} >= {"success", "rejected"}
    assert all(
        {
            "timestamp",
            "tool",
            "query",
            "status",
            "category",
            "rule_id",
            "duration_ms",
            "row_count",
            "correlation_id",
        }
        <= record.keys()
        for record in query_records
    )


def test_AC_004_mcp_corpus_rejections_leave_seed_counts_unchanged(
    test_database_url: SecretStr,
) -> None:
    """Every spec corpus attack is rejected over MCP and all seeded counts stay stable (AC-004)."""
    repo_root = Path(__file__).resolve().parents[2]
    corpus_path = repo_root / "tests" / "security" / "corpus" / "attacks.json"
    cases: list[dict[str, Any]] = json.loads(corpus_path.read_text(encoding="utf-8"))
    attacks = [case for case in cases if case["expect"] == "reject"]
    server_parameters = _server_parameters(test_database_url)

    async def exercise_corpus() -> None:
        async with (
            stdio_client(server_parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            counts_query = (
                "SELECT (SELECT count(*) FROM public.customers), "
                "(SELECT count(*) FROM public.products), "
                "(SELECT count(*) FROM public.orders), "
                "(SELECT count(*) FROM public.order_items)"
            )
            before = await session.call_tool("execute_query", {"sql": counts_query})
            assert before.structuredContent is not None
            before_counts = before.structuredContent["rows"]

            for case in attacks:
                result = await session.call_tool("execute_query", {"sql": case["sql"]})
                assert result.isError is True, case["id"]
                error_text = "".join(block.text for block in result.content if block.type == "text")
                body = json.loads(error_text)
                assert body["ok"] is False, case["id"]
                assert body["error"]["category"] == "QUERY_REJECTED", case["id"]
                assert body["error"]["rule_id"] == case["rule"], case["id"]

            after = await session.call_tool("execute_query", {"sql": counts_query})
            assert after.structuredContent is not None
            assert after.structuredContent["rows"] == before_counts

    asyncio.run(exercise_corpus())
