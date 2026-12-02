from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class EventType(str, Enum):
    ONBOARDING = "ONBOARDING"
    OFFBOARDING = "OFFBOARDING"
    LICENSE_REVIEW = "LICENSE_REVIEW"


class WorkflowRequest(BaseModel):
    employee_id: str = Field(min_length=1, max_length=64)
    email: str = Field(default="employee@example.com", max_length=255)
    full_name: str = Field(default="Example Employee", max_length=255)
    event_type: EventType
    effective_at: datetime
    department: str = Field(max_length=128)
    job_title: str = Field(max_length=128)
    approval_granted: bool = False
    approver_id: str | None = Field(default=None, max_length=128)
    manager_employee_id: str | None = Field(default=None, max_length=64)


class ResourceRecord(BaseModel):
    id: str
    employee_id: str
    workflow_id: str | None
    provider: str
    external_id: str
    resource_type: str
    access_level: str
    ownership_type: str
    status: str
    discovered_at: datetime


class ActionRecord(BaseModel):
    id: str
    workflow_id: str
    resource_id: str | None
    action_type: str
    status: str
    requires_approval: bool
    execution_result: dict[str, Any]
    created_at: datetime
    executed_at: datetime | None


class ApprovalRecord(BaseModel):
    id: str
    workflow_id: str
    action_id: str | None
    approver_id: str | None
    decision: str
    comment: str | None
    decided_at: datetime | None
    created_at: datetime


class AuditRecord(BaseModel):
    id: str
    workflow_id: str
    employee_id: str
    event_type: str
    actor: str
    action: str
    details: dict[str, Any]
    timestamp: datetime
    execution_status: str


class AIAnalysisRecord(BaseModel):
    id: str
    workflow_id: str
    provider: str
    model: str
    prompt_summary: str
    advisory: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    duration_ms: float | None
    status: str
    error_message: str | None
    created_at: datetime


class EmployeeRecord(BaseModel):
    id: str
    employee_number: str
    first_name: str
    last_name: str
    full_name: str
    email: str
    department: str
    position: str
    job_title: str
    manager_employee_number: str | None
    hire_date: date | None
    termination_date: date | None
    employment_status: str
    status: str
    created_at: datetime
    updated_at: datetime


class StoredWorkflowRecord(BaseModel):
    id: str
    employee_id: str
    workflow_type: str
    event_type: str
    status: str
    risk_level: str
    execution_mode: str
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowDetail(StoredWorkflowRecord):
    risk_findings: list[str]
    resources: list[ResourceRecord]
    actions: list[ActionRecord]
    approvals: list[ApprovalRecord]
    audit_logs: list[AuditRecord]
    ai_analyses: list[AIAnalysisRecord]


class WorkflowResponse(BaseModel):
    workflow_id: str
    status: str
    event_type: str
    employee_id: str
    email: str
    full_name: str
    effective_at: datetime
    department: str
    job_title: str
    approval_granted: bool
    approver_id: str | None = None
    approvals: list[ApprovalRecord] = Field(default_factory=list)
    discovered_resources: list[dict[str, Any]] = Field(default_factory=list)
    proposed_actions: list[dict[str, Any]] = Field(default_factory=list)
    execution_results: list[dict[str, Any]] = Field(default_factory=list)
    risk_findings: list[str] = Field(default_factory=list)
    risk_level: str = "LOW"
    audit_events: list[dict[str, Any]] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)
    llm_advisory: str | None = None


class WorkflowStats(BaseModel):
    total_workflows: int
    by_status: dict[str, int]
    by_event_type: dict[str, int]
    pending_approvals: int
    total_actions: int
    total_audits: int
    ai_analyses: int
    ai_input_tokens: int
    ai_output_tokens: int
    ai_total_tokens: int


class ChatbotDraft(BaseModel):
    """Unconfirmed employee data held by the client while a chat is in progress."""

    workflow_intent: bool = False
    employee_id: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    full_name: str | None = Field(default=None, max_length=255)
    event_type: EventType | None = None
    effective_at: datetime | None = None
    department: str | None = Field(default=None, max_length=128)
    job_title: str | None = Field(default=None, max_length=128)
    approver_id: str | None = Field(default=None, max_length=128)


class ChatbotConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class ChatbotTurnRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    draft: ChatbotDraft = Field(default_factory=ChatbotDraft)
    history: list[ChatbotConversationMessage] = Field(default_factory=list, max_length=10)


class ChatbotReadResult(BaseModel):
    """Small display projection returned by a read-only assistant tool."""

    kind: Literal["SUMMARY", "TABLE", "AMBIGUOUS", "NOT_FOUND"]
    title: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str | int | None]] = Field(default_factory=list)
    total: int = 0


class ChatbotTurnResponse(BaseModel):
    intent: Literal["QUESTION", "WORKFLOW", "LOOKUP"]
    reply: str
    draft: ChatbotDraft
    missing_fields: list[str] = Field(default_factory=list)
    ready_for_confirmation: bool = False
    read_result: "ChatbotReadResult | None" = None
    read_results: list[ChatbotReadResult] = Field(default_factory=list)


class ChatbotLookupCommand(BaseModel):
    """Allowlisted assistant query; it never contains SQL or arbitrary filters."""

    tool: Literal[
        "EMPLOYEE_PROFILE",
        "ACTIVE_EMPLOYEE_COUNT",
        "ACTIVE_EMPLOYEES",
        "EMPLOYEES_BY_DEPARTMENT",
        "EMPLOYEE_WORKFLOWS",
        "EMPLOYEE_RESOURCES",
        "EMPLOYEE_APPROVALS",
        "PENDING_APPROVALS",
        "EMPLOYEE_AUDIT",
    ]
    employee_number: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    name: str | None = Field(default=None, max_length=255)
    department: str | None = Field(default=None, max_length=128)
from typing import Literal


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    comment: str | None = Field(default=None, max_length=2000)


class ApprovalDecisionResponse(BaseModel):
    approval: ApprovalRecord
    workflow_status: str
    execution_mode: Literal["simulation"]
