from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class EventType(str, Enum):
    ONBOARDING = "ONBOARDING"
    OFFBOARDING = "OFFBOARDING"


class WorkflowRequest(BaseModel):
    employee_id: str
    email: str = "employee@example.com"
    full_name: str = "Example Employee"
    event_type: EventType
    effective_at: datetime
    department: str
    job_title: str
    approval_granted: bool = False
    approver_id: str | None = None


class WorkflowResponse(BaseModel):
    workflow_id: str
    status: str
    event_type: str
    employee_id: str
    discovered_resources: list[dict] = Field(default_factory=list)
    proposed_actions: list[dict] = Field(default_factory=list)
    execution_results: list[dict] = Field(default_factory=list)
    risk_findings: list[str] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)
    llm_advisory: str | None = None


class EmployeeRecord(BaseModel):
    id: str
    email: str
    full_name: str
    department: str
    job_title: str
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StoredWorkflowRecord(BaseModel):
    id: str
    employee_id: str
    workflow_type: str
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
