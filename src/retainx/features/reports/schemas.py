"""Report DTOs (FR-REP-01/02/03)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import Report
from retainx.domain.enums import ReportType


class GenerateReportRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_type: ReportType
    campaign_id: UUID | None = None  # required for CAMPAIGN reports
    customer_id: UUID | None = None  # required for CUSTOMER reports


class ReportDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    report_type: ReportType
    title: str
    generated_by: UUID
    parameters: dict[str, object]
    data_as_of: datetime
    created_at: datetime

    @classmethod
    def from_entity(cls, report: Report) -> ReportDTO:
        return cls(
            id=report.id,
            report_type=report.report_type,
            title=report.title,
            generated_by=report.generated_by,
            parameters=dict(report.parameters),
            data_as_of=report.data_as_of,
            created_at=report.created_at,
        )
