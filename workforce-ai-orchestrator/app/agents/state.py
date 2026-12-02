from operator import add
from typing import Annotated, Any, TypedDict


class WorkflowState(TypedDict, total=False):
    workflow_id: str
    employee_id: str
    email: str
    full_name: str
    event_type: str
    effective_at: str
    department: str
    job_title: str
    approval_granted: bool
    license_resources: list[dict[str, Any]]
    approver_id: str | None
    discovered_resources: list[dict[str, Any]]
    proposed_actions: list[dict[str, Any]]
    plan_validated: bool
    plan_validation_errors: list[str]
    risk_findings: list[str]
    risk_level: str
    llm_advisory: str
    ai_analysis: dict[str, Any]
    execution_results: list[dict[str, Any]]
    audit_events: list[dict[str, Any]]
    messages: Annotated[list[str], add]
    status: str
