"""Structured errors shared by metadata and query tools (FR-006, NFR-009)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class ErrorCategory(StrEnum):
    """Closed error categories from the MCP tools contract (FR-006)."""

    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    QUERY_REJECTED = "QUERY_REJECTED"
    SYNTAX_ERROR = "SYNTAX_ERROR"
    UNDEFINED_OBJECT = "UNDEFINED_OBJECT"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    TIMEOUT = "TIMEOUT"
    DATA_ERROR = "DATA_ERROR"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ErrorDetails(BaseModel):
    """Error object nested in an ErrorEnvelope (FR-006, NFR-009)."""

    model_config = ConfigDict(extra="forbid")

    category: ErrorCategory
    message: str
    sqlstate: str | None = None
    rule_id: str | None = None
    detail: str | None = None
    hint: str | None = None
    context: dict[str, Any] | None = None
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))


class ErrorEnvelope(BaseModel):
    """Top-level structured tool error shape (FR-006, NFR-009)."""

    model_config = ConfigDict(extra="forbid")

    ok: Literal[False] = False
    error: ErrorDetails


class DataBridgeError(Exception):
    """Expected service error carrying safe category, hint, and context (FR-006)."""

    def __init__(
        self,
        category: ErrorCategory,
        message: str,
        hint: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.message = message
        self.hint = hint
        self.context = context

    def to_envelope(self) -> ErrorEnvelope:
        """Create the public error response without exposing exception internals (FR-006)."""
        return ErrorEnvelope(
            error=ErrorDetails(
                category=self.category,
                message=self.message,
                hint=self.hint,
                context=self.context,
            )
        )
