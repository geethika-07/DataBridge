"""Shared database URL fixtures; integration tests skip when URLs are absent."""

from __future__ import annotations

import os

import pytest
from pydantic import SecretStr


@pytest.fixture(autouse=True)
def require_test_database_url() -> None:
    """Skip all integration tests unless the documented test URL is configured."""
    if not os.environ.get("DATABRIDGE_TEST_DATABASE_URL"):
        pytest.skip("Set DATABRIDGE_TEST_DATABASE_URL to run PostgreSQL integration tests.")


@pytest.fixture
def test_database_url() -> SecretStr:
    """Require the seeded read-only test database URL for integration tests."""
    value = os.environ.get("DATABRIDGE_TEST_DATABASE_URL")
    if not value:
        pytest.skip("Set DATABRIDGE_TEST_DATABASE_URL to run PostgreSQL integration tests.")
    return SecretStr(value)


@pytest.fixture
def test_admin_database_url() -> SecretStr:
    """Require an admin URL for privileged-role self-check tests."""
    value = os.environ.get("DATABRIDGE_TEST_ADMIN_DATABASE_URL")
    if not value:
        pytest.skip("Set DATABRIDGE_TEST_ADMIN_DATABASE_URL to run admin-role integration tests.")
    return SecretStr(value)
