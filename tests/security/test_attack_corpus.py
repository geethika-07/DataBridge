"""Spec-derived ATK-1xx to ATK-9xx corpus tests (SEC-001/002/008/009/012/014)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import SecretStr

from databridge.config import Settings
from databridge.security.policy import SecurityPolicy
from databridge.security.rules import QueryRejected, ValidatedQuery
from databridge.security.validator import validate

pytestmark = pytest.mark.security


def _policy() -> SecurityPolicy:
    """Create the default test policy without connecting to PostgreSQL (SEC-001)."""
    return SecurityPolicy.from_settings(
        Settings(database_url=SecretStr("postgresql+psycopg://test:placeholder@localhost/db"))
    )


def _cases() -> list[dict[str, Any]]:
    """Load frozen spec expectations from the versioned corpus (ATK-1xx to ATK-9xx)."""
    path = Path(__file__).parent / "corpus" / "attacks.json"
    return cast(list[dict[str, Any]], json.loads(path.read_text(encoding="utf-8")))


def test_ATK_001_corpus_has_unique_ids_and_required_verdict_counts() -> None:
    """The corpus has 120+ rejection cases, 30+ accepts, and stable unique IDs (SEC-012)."""
    cases = _cases()
    ids = [case["id"] for case in cases]

    assert len(ids) == len(set(ids))
    assert sum(case["expect"] == "reject" for case in cases) >= 120
    assert sum(case["expect"] == "accept" for case in cases) >= 30
    assert {case["group"] for case in cases} <= {
        "ATK-1xx",
        "ATK-2xx",
        "ATK-3xx",
        "ATK-4xx",
        "ATK-5xx",
        "ATK-6xx",
        "ATK-7xx",
        "ATK-8xx",
        "ATK-9xx",
    }


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["id"])
def test_ATK_corpus_case_matches_spec_verdict(case: dict[str, Any]) -> None:
    """Every corpus verdict and rejection rule is asserted independently (SEC-001/012)."""
    result = validate(case["sql"], _policy())

    if case["expect"] == "accept":
        assert case["rule"] is None
        assert isinstance(result, ValidatedQuery)
    else:
        assert case["expect"] == "reject"
        assert isinstance(result, QueryRejected)
        assert result.rule_id.value == case["rule"], case["id"]


def test_SEC_012_unexpected_validator_failure_returns_VAL_010(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unexpected parser internals fail closed as VAL-010 without leaking details (SEC-012)."""

    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("simulated private parser failure")

    monkeypatch.setattr("databridge.security.validator.sqlglot.parse", explode)
    result = validate("SELECT 1", _policy())

    assert isinstance(result, QueryRejected)
    assert result.rule_id.value == "VAL-010"
    assert "simulated" not in result.message
