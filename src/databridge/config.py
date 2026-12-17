"""Typed runtime settings loaded only from environment variables.

The MCP client passes configuration through the process environment; this module
does not load a ``.env`` file. Secret handling satisfies FR-009, SEC-011, and
NFR-009.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal, cast
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, SecretStr, ValidationError, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class ConfigError(ValueError):
    """Sanitized settings error with no underlying validation exception (SEC-011, NFR-009)."""


def _sanitize_validation_error(error: ValidationError, title: str) -> ValidationError:
    """Rebuild validation errors with redacted input and safe context (SEC-011, NFR-009)."""
    sanitized_errors = error.errors(include_input=False, include_url=False)
    for item in sanitized_errors:
        item["input"] = "[redacted]"
        context = item.get("ctx")
        if isinstance(context, dict) and "error" in context:
            context["error"] = ValueError(item["msg"])
    return ValidationError.from_exception_data(title, cast(Any, sanitized_errors))


def _normalize_allowed_schemas(value: object) -> object:
    """Normalize schema lists and reject empty or repeated entries (FR-011)."""
    if isinstance(value, str):
        schemas = [schema.strip() for schema in value.split(",")]
    elif isinstance(value, list) and all(isinstance(schema, str) for schema in value):
        schemas = [schema.strip() for schema in value]
    else:
        return value

    if any(not schema for schema in schemas):
        raise ValueError("must not contain empty schema entries")
    if len(set(schemas)) != len(schemas):
        raise ValueError("must not contain duplicate schemas")
    return schemas


class Settings(BaseSettings):
    """Validated DataBridge process settings (FR-009, SEC-011, NFR-009)."""

    model_config = SettingsConfigDict(
        env_prefix="DATABRIDGE_",
        env_file=None,
        hide_input_in_errors=True,
        validate_default=True,
    )

    def __init__(self, **data: Any) -> None:
        """Ensure direct construction errors also redact raw inputs (SEC-011, NFR-009)."""
        sanitized_error: ValidationError | None = None
        try:
            super().__init__(**data)
        except ValidationError as exc:
            sanitized_error = _sanitize_validation_error(exc, type(self).__name__)

        if sanitized_error is not None:
            raise sanitized_error

    database_url: SecretStr
    allowed_schemas: Annotated[list[str], NoDecode] = ["public"]
    statement_timeout_ms: int = Field(default=5000, ge=100, le=60000)
    lock_timeout_ms: int = Field(default=1000, ge=1, le=60000)
    idle_in_transaction_session_timeout_ms: int = Field(default=10000, ge=100, le=60000)
    max_page_size: int = Field(default=500, ge=1, le=5000)
    default_page_size: int = Field(default=50, ge=1)
    max_response_bytes: int = Field(default=100000, ge=1000, le=1000000)
    max_query_length: int = Field(default=10000, ge=100, le=100000)
    pool_size: int = Field(default=5, ge=1, le=20)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    audit_log_path: Path = Path("./logs/audit.jsonl")

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        """Require the psycopg PostgreSQL URL scheme without exposing credentials."""
        url = value.get_secret_value()
        if not url.startswith("postgresql+psycopg://"):
            raise ValueError("must use the postgresql+psycopg:// URL scheme")

        malformed = False
        try:
            parsed = urlsplit(url)
            hostname = parsed.hostname
            _port = parsed.port
        except ValueError:
            malformed = True
            hostname = None

        if malformed:
            raise ValueError("must be a valid postgresql+psycopg URL")
        if not hostname:
            raise ValueError("must include a host")
        return value

    @field_validator("allowed_schemas", mode="before")
    @classmethod
    def parse_allowed_schemas(cls, value: object) -> object:
        """Parse the comma-separated schema environment value (FR-011)."""
        return _normalize_allowed_schemas(value)

    @field_validator("default_page_size")
    @classmethod
    def validate_default_page_size(cls, value: int, info: ValidationInfo) -> int:
        """Keep the default page size within the configured hard maximum."""
        maximum = info.data.get("max_page_size")
        if isinstance(maximum, int) and value > maximum:
            raise ValueError(f"must not exceed max_page_size ({maximum})")
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: object) -> object:
        """Normalize log-level names before checking the supported set."""
        if isinstance(value, str):
            return value.upper()
        return value

    @property
    def safe_database_url(self) -> str:
        """Return the database URL with its password masked (SEC-011, NFR-009)."""
        url = self.database_url.get_secret_value()
        parsed = urlsplit(url)
        password = parsed.password
        if password is None:
            return url

        hostname = parsed.hostname
        if hostname is None:
            return url
        host = f"[{hostname}]" if ":" in hostname else hostname
        port = parsed.port
        if port is not None:
            host = f"{host}:{port}"

        username = parsed.username or ""
        safe_netloc = f"{username}:***@{host}"
        return urlunsplit(parsed._replace(netloc=safe_netloc))


def load_settings() -> Settings:
    """Load environment-only settings with sanitized missing/invalid variable errors.

    The reported variable names help operators fix configuration without
    returning any submitted secret values (FR-009, SEC-011, NFR-009).
    """
    error_message = ""
    try:
        # BaseSettings supplies required fields from its configured environment source.
        return Settings()
    except ValidationError as exc:
        variable_names: set[str] = set()
        error_details: list[str] = []
        for error in exc.errors(
            include_input=False,
            include_url=False,
            include_context=False,
        ):
            location = error.get("loc", ())
            if location and isinstance(location[0], str):
                field_name = location[0]
                variable_name = f"DATABRIDGE_{field_name.upper()}"
                variable_names.add(variable_name)
                message = str(error["msg"])
                while message.startswith("Value error, "):
                    message = message.removeprefix("Value error, ")
                error_details.append(f"{variable_name}: {message}")
            elif not location:
                variable_names.update({"DATABRIDGE_DEFAULT_PAGE_SIZE", "DATABRIDGE_MAX_PAGE_SIZE"})

        if not variable_names:
            variable_names.add("DATABRIDGE_*")
        names = ", ".join(sorted(variable_names))
        detail = (
            "; ".join(error_details) if error_details else "required value is missing or invalid"
        )
        error_message = f"Invalid or missing DataBridge setting(s): {names}. {detail}"

    # Raise after leaving the except block so the ValidationError is not chained.
    raise ConfigError(error_message)
