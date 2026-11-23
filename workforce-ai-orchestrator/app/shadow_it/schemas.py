from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

FindingStatus = Literal["NEW", "ACCEPTED", "BLOCKED", "IN_REVIEW"]
FindingDecision = Literal["ACCEPT", "BLOCK", "REVIEW"]
RiskBand = Literal["LOW", "MEDIUM", "HIGH"]


class ShadowFindingRecord(BaseModel):
    id: UUID
    scan_id: UUID
    application_id: UUID | None
    application_name: str
    provider_key: str
    category: str
    tool_nature: str
    risk_summary: str
    source: str
    affected_users: list[str]
    data_scopes: list[str]
    is_ai_tool: bool
    risk_score: int = Field(ge=0, le=100)
    risk_band: RiskBand
    status: FindingStatus
    decision_by: str | None
    decision_at: datetime | None
    detected_at: datetime


class DiscoveryScanRecord(BaseModel):
    id: UUID
    source: str
    mode: str
    created_at: datetime
    status: str
    finding_count: int


class ScanResponse(BaseModel):
    scans: list[DiscoveryScanRecord]
    findings: list[ShadowFindingRecord]


class ShadowDecisionRequest(BaseModel):
    decision: FindingDecision
    comment: str | None = Field(default=None, max_length=1000)
