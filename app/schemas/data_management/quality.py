"""Schemas for the data quality validation report."""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List

from pydantic import BaseModel, Field


class Severity(str, Enum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"


class CheckResult(BaseModel):
    """Result of a single quality check."""

    check: str = Field(..., description="Machine-readable check name.")
    severity: Severity
    message: str = Field(..., description="Human-readable one-line summary.")
    details: Dict[str, Any] = Field(
        default_factory=dict,
        description="Structured detail: affected channels, dates, values, etc.",
    )


class ValidationSummary(BaseModel):
    total_checks: int
    ok: int
    warnings: int
    errors: int


class ValidationReport(BaseModel):
    """Full data quality report returned by GET /datasets/{id}/validate."""

    dataset_id: str
    status: Severity = Field(
        ..., description="Worst severity across all individual checks."
    )
    checks: List[CheckResult]
    summary: ValidationSummary
    validated_at: datetime
