"""Phase 3 plan and audit contracts (FR-007, FR-008, SEC-010, SEC-013)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import SecretStr

from databridge.audit import write_query_audit
from databridge.config import Settings
from databridge.execution.executor import _summarize_plan, build_explain_statement
from databridge.security.policy import SecurityPolicy
from databridge.security.rules import ValidatedQuery
from databridge.security.validator import validate

pytestmark = pytest.mark.unit


def _settings() -> Settings:
    """Return offline settings for plan construction (FR-009)."""
    return Settings(database_url=SecretStr("postgresql+psycopg://user:placeholder@localhost/db"))


def test_SEC_010_server_built_explain_has_no_analyze_and_regenerates_ast() -> None:
    """Only validated AST SQL is nested beneath server-owned non-ANALYZE EXPLAIN."""
    settings = _settings()
    query = validate("SELECT 1 -- ignored", SecurityPolicy.from_settings(settings))
    assert isinstance(query, ValidatedQuery)
    statement = build_explain_statement(query)
    assert statement.startswith("EXPLAIN (FORMAT JSON) SELECT 1")
    assert "ANALYZE" not in statement


def test_FR_007_plan_summary_is_mechanical_and_ordered() -> None:
    """Plan summary extracts costs and scan node names in deterministic tree order."""
    plan = [
        {
            "Plan": {
                "Node Type": "Hash Join",
                "Total Cost": 9.5,
                "Plan Rows": 3,
                "Plans": [
                    {"Node Type": "Seq Scan", "Schema": "public", "Relation Name": "customers"},
                    {"Node Type": "Index Scan", "Schema": "public", "Relation Name": "orders"},
                ],
            }
        }
    ]
    assert _summarize_plan(plan) == {
        "total_cost": 9.5,
        "plan_rows": 3,
        "node_types": ["Hash Join", "Seq Scan", "Index Scan"],
        "seq_scans": ["public.customers"],
        "index_scans": ["public.orders"],
    }


def test_FR_008_SEC_013_audit_jsonl_masks_literals_and_creates_directory(tmp_path: Path) -> None:
    """Audit is valid JSONL, creates parents, and masks likely credential literals."""
    path = tmp_path / "nested" / "audit.jsonl"
    write_query_audit(
        path,
        tool="execute_query",
        query="SELECT 'secret-password' AS token",
        status="rejected",
        duration_ms=2,
        category="QUERY_REJECTED",
        rule_id="VAL-003",
    )
    raw = path.read_text(encoding="utf-8")
    record = json.loads(raw)
    assert raw.endswith("\n")
    assert record["status"] == "rejected"
    assert record["rule_id"] == "VAL-003"
    assert record["correlation_id"]
    assert "secret-password" not in raw
