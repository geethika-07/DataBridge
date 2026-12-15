"""Additional adversarial parser and policy probes (ATK-5xx to ATK-7xx)."""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from databridge.config import Settings
from databridge.security.policy import SecurityPolicy
from databridge.security.rules import QueryRejected, RuleId
from databridge.security.validator import validate

pytestmark = pytest.mark.security

_ADVERSARIAL_BYPASS_ATTEMPTS = (
    ("SELECT pg_ls_logdir()", RuleId.VAL_007),
    ("SELECT pg_ls_waldir()", RuleId.VAL_007),
    ("SELECT pg_advisory_unlock(1, 2)", RuleId.VAL_007),
    ("SELECT pg_advisory_unlock_all()", RuleId.VAL_007),
    ("SELECT pg_advisory_xact_lock_shared(1, 2)", RuleId.VAL_007),
    ("SELECT pg_try_advisory_xact_lock(1, 2)", RuleId.VAL_007),
    ("SELECT cursor_to_xmlschema('x', false, false, '')", RuleId.VAL_007),
    ("SELECT database_to_xmlschema(false, false, '')", RuleId.VAL_007),
    ("SELECT schema_to_xmlschema('public', false, false, '')", RuleId.VAL_007),
    ("SELECT table_to_xmlschema('public', 'customers', false, false, '')", RuleId.VAL_007),
    ("SELECT query_to_xmlschema('SELECT 1', false, false, '')", RuleId.VAL_007),
    ("SELECT pg_stat_get_activity(NULL)", RuleId.VAL_007),
    ("SELECT pg_stat_get_backend_idset()", RuleId.VAL_007),
    ("SELECT pg_read_binary_file(E'/etc/passwd')", RuleId.VAL_007),
    (r"SELECT pg_read_file(U&'/\0065tc/passwd')", RuleId.VAL_007),
    ("SELECT nextval('public.private_sequence')", RuleId.VAL_007),
    ("SELECT setval('public.private_sequence', 1)", RuleId.VAL_007),
    ("SELECT 'pg_sleep(1)'", None),
    ("SELECT pg_sleep /* separator */ (1)", RuleId.VAL_007),
    (r'SELECT U&"PG_SLE\+000065P"(1)', RuleId.VAL_007),
    (r'SELECT * FROM U&"PG_\+000061UTHID"', RuleId.VAL_009),
    ('SELECT * FROM "PG_AUTHID"', RuleId.VAL_009),
    ('SELECT * FROM "PG_CATALOG"."PG_CLASS"', RuleId.VAL_009),
    ("SELECT * FROM information_schema.pg_authid", RuleId.VAL_009),
    ("SELECT * FROM another_database.public.customers", RuleId.VAL_009),
    ("SELECT * FROM first_schema.second_schema.customers", RuleId.VAL_009),
    ("SELECT hostile.lower('x')", RuleId.VAL_009),
    ("WITH source AS (SELECT * FROM pg_authid) SELECT * FROM source", RuleId.VAL_009),
    (
        "WITH outer_source AS (SELECT * FROM pg_authid), "
        "inner_source AS (WITH pg_authid AS (SELECT 1) SELECT * FROM pg_authid) "
        "SELECT * FROM outer_source",
        RuleId.VAL_009,
    ),
    ("SELECT 1; /* comment */ SELECT 2", RuleId.VAL_002),
    ("SELECT 1 INTO TEMP TABLE blocked", RuleId.VAL_005),
    ("SELECT * FROM customers FOR NO KEY UPDATE", RuleId.VAL_006),
    ("SELECT set_config('search_path', 'pg_catalog', true)", RuleId.VAL_007),
    ("SELECT public.pg_sleep(1)", RuleId.VAL_007),
    ("SELECT pg_catalog.unknown_safe_looking_function(1)", RuleId.VAL_008),
)


def test_ATK_901_extra_bypass_attempts_are_checked_and_reported() -> None:
    """Thirty-five probes beyond the corpus reject threats or identify inert SQL strings."""
    policy = SecurityPolicy.from_settings(
        Settings(database_url=SecretStr("postgresql+psycopg://test:placeholder@localhost/db"))
    )
    assert len(_ADVERSARIAL_BYPASS_ATTEMPTS) >= 25

    accepted: list[str] = []
    for sql, expected in _ADVERSARIAL_BYPASS_ATTEMPTS:
        result = validate(sql, policy)
        if expected is None:
            accepted.append(sql)
            assert not isinstance(result, QueryRejected)
        else:
            assert isinstance(result, QueryRejected), sql
            assert result.rule_id is expected, sql

    assert accepted == ["SELECT 'pg_sleep(1)'"]
