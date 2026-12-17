"""Validated query tool arguments (FR-004, FR-005, SEC-006)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ExecuteQueryInput(BaseModel):
    """Strict request arguments for one bounded query page (FR-004, FR-005)."""

    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1)
    page: int = Field(default=1, ge=1, strict=True, le=2**63 - 1)
    page_size: int | None = Field(default=None, ge=1, strict=True, le=2**63 - 1)
