"""Configuration behavior tests for FR-009, SEC-011, and NFR-009."""

from __future__ import annotations

import traceback
from pathlib import Path

import pytest
from pydantic import ValidationError

from databridge.config import ConfigError, Settings, load_settings

pytestmark = pytest.mark.unit

_ENV_KEYS = (
    "DATABASE_URL",
    "ALLOWED_SCHEMAS",
    "STATEMENT_TIMEOUT_MS",
    "LOCK_TIMEOUT_MS",
    "IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS",
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "MAX_RESPONSE_BYTES",
    "MAX_QUERY_LENGTH",
    "POOL_SIZE",
    "LOG_LEVEL",
    "AUDIT_LOG_PATH",
)
# Synthetic credential used only in tests of redaction.
_PASSWORD = "test-password-never-display"  # noqa: S105
_DATABASE_URL = f"postgresql+psycopg://dbuser:{_PASSWORD}@localhost:5432/databridge_test"


@pytest.fixture(autouse=True)
def clear_settings_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep settings tests independent of the developer's environment."""
    for key in _ENV_KEYS:
        monkeypatch.delenv(f"DATABRIDGE_{key}", raising=False)


def set_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide the required URL without connecting to a database."""
    monkeypatch.setenv("DATABRIDGE_DATABASE_URL", _DATABASE_URL)


def exception_chain_text(error: BaseException) -> str:
    """Collect exception strings, reprs, tracebacks, causes, and contexts (SEC-011)."""
    pending = [error]
    seen: set[int] = set()
    parts: list[str] = []
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        parts.extend(
            [
                str(current),
                repr(current),
                "".join(
                    traceback.format_exception(
                        type(current),
                        current,
                        current.__traceback__,
                    )
                ),
            ]
        )
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None:
            pending.append(current.__context__)
    return "\n".join(parts)


def test_FR_009_defaults_match_env_example(monkeypatch: pytest.MonkeyPatch) -> None:
    """Defaults match the server settings documented in .env.example."""
    set_database_url(monkeypatch)

    settings = load_settings()

    assert settings.database_url.get_secret_value() == _DATABASE_URL
    assert settings.allowed_schemas == ["public"]
    assert settings.statement_timeout_ms == 5000
    assert settings.lock_timeout_ms == 1000
    assert settings.idle_in_transaction_session_timeout_ms == 10000
    assert settings.default_page_size == 50
    assert settings.max_page_size == 500
    assert settings.max_response_bytes == 100000
    assert settings.max_query_length == 10000
    assert settings.pool_size == 5
    assert settings.log_level == "INFO"
    assert settings.audit_log_path == Path("./logs/audit.jsonl")


def test_FR_009_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """Environment variables override defaults and normalize supported values."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_ALLOWED_SCHEMAS", " public, sales ")
    monkeypatch.setenv("DATABRIDGE_STATEMENT_TIMEOUT_MS", "6000")
    monkeypatch.setenv("DATABRIDGE_LOCK_TIMEOUT_MS", "1200")
    monkeypatch.setenv("DATABRIDGE_IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS", "12000")
    monkeypatch.setenv("DATABRIDGE_MAX_PAGE_SIZE", "1000")
    monkeypatch.setenv("DATABRIDGE_DEFAULT_PAGE_SIZE", "800")
    monkeypatch.setenv("DATABRIDGE_MAX_RESPONSE_BYTES", "200000")
    monkeypatch.setenv("DATABRIDGE_MAX_QUERY_LENGTH", "20000")
    monkeypatch.setenv("DATABRIDGE_POOL_SIZE", "10")
    monkeypatch.setenv("DATABRIDGE_LOG_LEVEL", "warning")
    monkeypatch.setenv("DATABRIDGE_AUDIT_LOG_PATH", "./var/audit.log")

    settings = load_settings()

    assert settings.allowed_schemas == ["public", "sales"]
    assert settings.statement_timeout_ms == 6000
    assert settings.lock_timeout_ms == 1200
    assert settings.idle_in_transaction_session_timeout_ms == 12000
    assert settings.default_page_size == 800
    assert settings.max_page_size == 1000
    assert settings.max_response_bytes == 200000
    assert settings.max_query_length == 20000
    assert settings.pool_size == 10
    assert settings.log_level == "WARNING"
    assert settings.audit_log_path == Path("./var/audit.log")


def test_FR_009_missing_database_url_lists_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing required database configuration is reported by environment name."""
    monkeypatch.delenv("DATABRIDGE_DATABASE_URL", raising=False)

    with pytest.raises(ValueError, match="DATABRIDGE_DATABASE_URL"):
        load_settings()


def test_SEC_011_wrong_database_url_scheme_does_not_echo_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject non-psycopg URLs without including submitted credentials in the error."""
    monkeypatch.setenv("DATABRIDGE_DATABASE_URL", f"postgresql://dbuser:{_PASSWORD}@localhost/db")

    with pytest.raises(ValueError) as error:
        load_settings()

    assert "DATABRIDGE_DATABASE_URL" in str(error.value)
    assert _PASSWORD not in str(error.value)


def test_SEC_011_direct_validation_error_does_not_echo_url_or_password() -> None:
    """Pydantic validation errors also redact the URL stored as SecretStr."""
    wrong_url = f"postgresql://dbuser:{_PASSWORD}@localhost/databridge_test"

    with pytest.raises(ValidationError) as error:
        # Pydantic accepts string input and parses it into the SecretStr field.
        Settings(database_url=wrong_url)

    assert wrong_url not in str(error.value)
    assert wrong_url not in repr(error.value)
    assert wrong_url not in repr(error.value.errors())
    assert _PASSWORD not in str(error.value)
    assert _PASSWORD not in repr(error.value)
    assert _PASSWORD not in repr(error.value.errors())
    assert error.value.__cause__ is None
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    ("url", "password", "invalid_log_level"),
    [
        ("mysql://user:WrongSchemeSecret@localhost/db", "WrongSchemeSecret", False),
        (
            "postgresql+psycopg://user:MissingHostSecret@/db",
            "MissingHostSecret",
            False,
        ),
        (
            "postgresql+psycopg://user:p@ss:w/rd@localhost/db",
            "p@ss:w/rd",
            True,
        ),
        (
            "postgresql+psycopg://user:MalformedSecret@[::1/db",
            "MalformedSecret",
            False,
        ),
    ],
    ids=["wrong-scheme", "missing-host", "special-password-invalid-field", "malformed-url"],
)
def test_SEC_011_load_error_chain_never_contains_database_password(
    url: str,
    password: str,
    invalid_log_level: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Loader errors and their complete exception chains never contain passwords."""
    monkeypatch.setenv("DATABRIDGE_DATABASE_URL", url)
    if invalid_log_level:
        monkeypatch.setenv("DATABRIDGE_LOG_LEVEL", "TRACE")

    with pytest.raises(ConfigError) as error:
        load_settings()

    assert password not in exception_chain_text(error.value)
    assert error.value.__cause__ is None
    assert error.value.__context__ is None


def test_SEC_011_ConfigError_has_no_validation_error_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ConfigError is raised outside the ValidationError handler."""
    monkeypatch.setenv(
        "DATABRIDGE_DATABASE_URL",
        f"mysql://dbuser:{_PASSWORD}@localhost/db",
    )

    with pytest.raises(ConfigError) as error:
        load_settings()

    assert error.value.__cause__ is None
    assert error.value.__context__ is None
    assert _PASSWORD not in exception_chain_text(error.value)


@pytest.mark.parametrize(
    ("env_name", "minimum", "maximum"),
    [
        ("STATEMENT_TIMEOUT_MS", 100, 60000),
        ("MAX_PAGE_SIZE", 1, 5000),
        ("MAX_RESPONSE_BYTES", 1000, 1000000),
        ("MAX_QUERY_LENGTH", 100, 100000),
        ("POOL_SIZE", 1, 20),
    ],
)
def test_FR_009_range_boundaries_are_accepted(
    monkeypatch: pytest.MonkeyPatch,
    env_name: str,
    minimum: int,
    maximum: int,
) -> None:
    """Each configured numeric limit accepts its inclusive lower and upper bounds."""
    set_database_url(monkeypatch)
    for value in (minimum, maximum):
        monkeypatch.setenv(f"DATABRIDGE_{env_name}", str(value))
        if env_name == "MAX_PAGE_SIZE":
            monkeypatch.setenv("DATABRIDGE_DEFAULT_PAGE_SIZE", str(min(50, value)))
        assert load_settings()


@pytest.mark.parametrize(
    ("env_name", "invalid_value"),
    [
        ("STATEMENT_TIMEOUT_MS", 99),
        ("STATEMENT_TIMEOUT_MS", 60001),
        ("MAX_PAGE_SIZE", 0),
        ("MAX_PAGE_SIZE", 5001),
        ("MAX_RESPONSE_BYTES", 999),
        ("MAX_RESPONSE_BYTES", 1000001),
        ("MAX_QUERY_LENGTH", 99),
        ("MAX_QUERY_LENGTH", 100001),
        ("POOL_SIZE", 0),
        ("POOL_SIZE", 21),
    ],
)
def test_FR_009_values_just_outside_ranges_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
    env_name: str,
    invalid_value: int,
) -> None:
    """Values just outside every configured numeric range are rejected."""
    set_database_url(monkeypatch)
    monkeypatch.setenv(f"DATABRIDGE_{env_name}", str(invalid_value))

    with pytest.raises(ValueError, match=f"DATABRIDGE_{env_name}"):
        load_settings()


@pytest.mark.parametrize("value", ["1", "500"])
def test_FR_009_default_page_size_range_boundaries(
    value: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default page size accepts one and the default configured maximum."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_DEFAULT_PAGE_SIZE", value)

    assert load_settings().default_page_size == int(value)


@pytest.mark.parametrize("value", ["0", "501"])
def test_FR_009_default_page_size_outside_range_rejected(
    value: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default page size rejects values below one or above max_page_size."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_DEFAULT_PAGE_SIZE", value)

    with pytest.raises(ValueError, match="DATABRIDGE_DEFAULT_PAGE_SIZE"):
        load_settings()


def test_FR_009_default_page_size_cannot_exceed_configured_max(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cross-field page-size constraint uses the configured maximum."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_MAX_PAGE_SIZE", "25")
    monkeypatch.setenv("DATABRIDGE_DEFAULT_PAGE_SIZE", "26")

    with pytest.raises(ValueError, match="DATABRIDGE_DEFAULT_PAGE_SIZE"):
        load_settings()


def test_FR_009_allowed_schemas_parse_comma_separated_and_trimmed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Comma-separated schema values are parsed and surrounding whitespace is removed."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_ALLOWED_SCHEMAS", " public, sales ")

    assert load_settings().allowed_schemas == ["public", "sales"]


@pytest.mark.parametrize("value", ["public,,sales", "public,   ,sales", ""])
def test_FR_009_allowed_schemas_reject_empty_entries(
    value: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty schema entries, including an empty whole value, are rejected."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_ALLOWED_SCHEMAS", value)

    with pytest.raises(ValueError, match="DATABRIDGE_ALLOWED_SCHEMAS"):
        load_settings()


def test_FR_009_validation_message_does_not_repeat_value_error_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sanitized config errors retain the useful cause without duplicated Pydantic prefixes."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_ALLOWED_SCHEMAS", "public,,sales")

    with pytest.raises(ValueError) as error:
        load_settings()

    assert "must not contain empty schema entries" in str(error.value)
    assert "Value error, Value error," not in str(error.value)


def test_FR_009_allowed_schemas_reject_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated schema names are rejected after whitespace trimming."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_ALLOWED_SCHEMAS", "public, sales,public")

    with pytest.raises(ValueError, match="DATABRIDGE_ALLOWED_SCHEMAS"):
        load_settings()


def test_FR_009_log_level_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    """A supported mixed-case log level is normalized to uppercase."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_LOG_LEVEL", "dEbUg")

    assert load_settings().log_level == "DEBUG"


def test_FR_009_invalid_log_level_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unknown log levels are rejected with their environment variable identified."""
    set_database_url(monkeypatch)
    monkeypatch.setenv("DATABRIDGE_LOG_LEVEL", "TRACE")

    with pytest.raises(ValueError, match="DATABRIDGE_LOG_LEVEL"):
        load_settings()


def test_SEC_011_and_NFR_009_secret_is_redacted_from_common_representations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Settings repr, str, and model dumps do not expose the database password."""
    set_database_url(monkeypatch)
    settings = load_settings()

    representations = (
        repr(settings),
        str(settings),
        repr(settings.model_dump()),
        str(settings.model_dump()),
        settings.model_dump_json(),
    )
    assert all(_PASSWORD not in representation for representation in representations)


def test_SEC_011_and_NFR_009_safe_database_url_masks_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The safe URL preserves connection details while replacing the password."""
    set_database_url(monkeypatch)

    assert load_settings().safe_database_url == (
        "postgresql+psycopg://dbuser:***@localhost:5432/databridge_test"
    )


def test_SEC_011_unencoded_url_password_with_slash_and_at_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reserved characters that corrupt URL authority parsing fail without leaking."""
    secret_fragment = "p@ss:w/rd"  # noqa: S105
    monkeypatch.setenv(
        "DATABRIDGE_DATABASE_URL",
        f"postgresql+psycopg://user:{secret_fragment}@localhost/db",
    )

    with pytest.raises(ConfigError) as error:
        load_settings()

    assert secret_fragment not in str(error.value)
    assert secret_fragment not in repr(error.value)
    assert secret_fragment not in exception_chain_text(error.value)


def test_SEC_011_percent_encoded_special_password_is_masked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Encoded URL credentials are accepted and wholly replaced in safe output."""
    encoded_value = "p%40ss%3Aw%2Frd"
    decoded_value = "p@ss:w/rd"
    monkeypatch.setenv(
        "DATABRIDGE_DATABASE_URL",
        f"postgresql+psycopg://user:{encoded_value}@localhost/db",
    )

    safe_url = load_settings().safe_database_url

    assert safe_url == "postgresql+psycopg://user:***@localhost/db"
    assert encoded_value not in safe_url
    assert decoded_value not in safe_url


def test_SEC_011_safe_database_url_preserves_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """A configured connection port is retained when masking the password."""
    monkeypatch.setenv(
        "DATABRIDGE_DATABASE_URL",
        "postgresql+psycopg://user:secret@localhost:5544/db",
    )

    assert load_settings().safe_database_url == "postgresql+psycopg://user:***@localhost:5544/db"


def test_SEC_011_safe_database_url_without_password_is_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A URL that contains no password is returned exactly as supplied."""
    url = "postgresql+psycopg://user@localhost:5432/db?sslmode=require"
    monkeypatch.setenv("DATABRIDGE_DATABASE_URL", url)

    assert load_settings().safe_database_url == url


def test_SEC_011_safe_database_url_brackets_ipv6_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """IPv6 hosts remain bracketed and keep their port in safe URLs."""
    monkeypatch.setenv(
        "DATABRIDGE_DATABASE_URL",
        "postgresql+psycopg://user:secret@[2001:db8::1]:5433/db?sslmode=require",
    )

    assert load_settings().safe_database_url == (
        "postgresql+psycopg://user:***@[2001:db8::1]:5433/db?sslmode=require"
    )


@pytest.mark.parametrize("port", ["not-a-number", "70000"])
def test_SEC_011_invalid_url_port_is_rejected_without_echoing_credentials(
    port: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-numeric and out-of-range URL ports fail with a static message."""
    secret_marker = "port-secret"  # noqa: S105
    monkeypatch.setenv(
        "DATABRIDGE_DATABASE_URL",
        f"postgresql+psycopg://user:{secret_marker}@localhost:{port}/db",
    )

    with pytest.raises(ConfigError) as error:
        load_settings()

    assert secret_marker not in exception_chain_text(error.value)
