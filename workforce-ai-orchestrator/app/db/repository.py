from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select

from app.core.config import settings
from app.db.models import (
    AIAnalysis,
    Approval,
    AuditLog,
    Employee,
    Resource,
    Workflow,
    WorkflowAction,
)
from app.db.session import SessionLocal
from app.schemas import WorkflowRequest


class EmployeeEmailConflict(Exception):
    """Raised when an email is already attached to a different employee number."""


class EmployeeManagerNotFound(Exception):
    """Raised when a supplied manager employee number does not exist."""


def _split_name(value: str) -> tuple[str, str]:
    parts = value.strip().split(maxsplit=1)
    return (parts[0], parts[1] if len(parts) > 1 else "")


def _safe_state_summary(result: dict) -> dict:
    """Keep only non-identifying orchestration notes in the workflow JSON document."""
    return {"messages": list(result.get("messages", []))}


async def create_workflow_record(workflow_id: str, request: WorkflowRequest) -> None:
    workflow_uuid = UUID(str(workflow_id))
    first_name, last_name = _split_name(request.full_name)

    async with SessionLocal() as session, session.begin():
        employee = await session.scalar(
            select(Employee).where(Employee.employee_number == request.employee_id)
        )
        email_owner = await session.scalar(
            select(Employee).where(Employee.email == request.email)
        )
        if email_owner is not None and (
            employee is None or email_owner.id != employee.id
        ):
            raise EmployeeEmailConflict

        manager = None
        if request.manager_employee_id:
            manager = await session.scalar(
                select(Employee).where(
                    Employee.employee_number == request.manager_employee_id
                )
            )
            if manager is None:
                raise EmployeeManagerNotFound

        if employee is None:
            employee = Employee(
                id=uuid4(),
                employee_number=request.employee_id,
                first_name=first_name,
                last_name=last_name,
                email=request.email,
                department=request.department,
                position=request.job_title,
                manager_id=manager.id if manager else None,
                hire_date=(
                    request.effective_at.date()
                    if request.event_type.value == "ONBOARDING"
                    else None
                ),
                termination_date=(
                    request.effective_at.date()
                    if request.event_type.value == "OFFBOARDING"
                    else None
                ),
                employment_status="PENDING",
            )
            session.add(employee)
        else:
            employee.first_name = first_name
            employee.last_name = last_name
            employee.email = request.email
            employee.department = request.department
            employee.position = request.job_title
            if manager:
                employee.manager_id = manager.id
            if request.event_type.value == "ONBOARDING":
                employee.hire_date = request.effective_at.date()
            elif request.event_type.value == "OFFBOARDING":
                employee.termination_date = request.effective_at.date()

        session.add(
            Workflow(
                id=workflow_uuid,
                employee_id=employee.id,
                event_type=request.event_type.value,
                status="RUNNING",
                risk_level="LOW",
                risk_findings=[],
                execution_mode="simulation",
                started_at=datetime.now(UTC),
                state_json={},
            )
        )


async def save_workflow_result(
    workflow_id: str, request: WorkflowRequest, result: dict
) -> None:
    workflow_uuid = UUID(str(workflow_id))
    now = datetime.now(UTC)

    async with SessionLocal() as session, session.begin():
        workflow = await session.get(Workflow, workflow_uuid)
        employee = await session.scalar(
            select(Employee).where(Employee.employee_number == request.employee_id)
        )
        if workflow is None or employee is None:
            raise LookupError("Workflow or employee record is missing")

        status = result.get("status", "UNKNOWN")
        workflow.status = status
        workflow.risk_level = result.get("risk_level", "LOW")
        workflow.risk_findings = list(result.get("risk_findings", []))
        workflow.execution_mode = "simulation"
        workflow.completed_at = None if status == "NEEDS_APPROVAL" else now
        workflow.state_json = _safe_state_summary(result)

        resource_by_external: dict[tuple[str, str], Resource] = {}
        for item in result.get("discovered_resources", []):
            key = (item["provider"], item["external_id"])
            resource = await session.scalar(
                select(Resource).where(
                    Resource.employee_id == employee.id,
                    Resource.workflow_id == workflow_uuid,
                    Resource.provider == key[0],
                    Resource.external_id == key[1],
                )
            )
            values = {
                "workflow_id": workflow_uuid,
                "resource_type": item.get("resource_type", "UNKNOWN"),
                "access_level": item.get("access_level", "STANDARD"),
                "ownership_type": item.get("ownership_type", "PERSONAL"),
                "status": item.get("status", "UNKNOWN"),
                "metadata_json": jsonable_encoder(item),
            }
            if resource is None:
                resource = Resource(
                    id=uuid4(),
                    employee_id=employee.id,
                    provider=key[0],
                    external_id=key[1],
                    **values,
                )
                session.add(resource)
            else:
                for field, value in values.items():
                    setattr(resource, field, value)
            resource_by_external[key] = resource

        await session.flush()

        execution_by_external = {
            (item.get("provider"), item.get("resource_id")): item
            for item in result.get("execution_results", [])
        }
        for proposed in result.get("proposed_actions", []):
            key = (proposed.get("provider", ""), proposed.get("resource_id", ""))
            resource = resource_by_external.get(key)
            action_type = proposed.get("action", "UNKNOWN")
            action = await session.scalar(
                select(WorkflowAction).where(
                    WorkflowAction.workflow_id == workflow_uuid,
                    WorkflowAction.action_type == action_type,
                    WorkflowAction.resource_id == (resource.id if resource else None),
                )
            )
            execution_result = execution_by_external.get(key, {})
            if execution_result:
                action_status = "SIMULATED"
            elif status == "NEEDS_APPROVAL":
                action_status = "PENDING_APPROVAL"
            else:
                action_status = "PROPOSED"

            if action is None:
                action = WorkflowAction(
                    id=uuid4(),
                    workflow_id=workflow_uuid,
                    resource_id=resource.id if resource else None,
                    action_type=action_type,
                    status=action_status,
                    requires_approval=bool(proposed.get("requires_approval", False)),
                    execution_result=jsonable_encoder(execution_result),
                    executed_at=now if execution_result else None,
                )
                session.add(action)
            else:
                action.status = action_status
                action.requires_approval = bool(
                    proposed.get("requires_approval", False)
                )
                action.execution_result = jsonable_encoder(execution_result)
                action.executed_at = now if execution_result else None

            await session.flush()
            if action.requires_approval:
                approval = await session.scalar(
                    select(Approval).where(
                        Approval.workflow_id == workflow_uuid,
                        Approval.action_id == action.id,
                    )
                )
                decision = "PENDING" if action.requires_approval else "NOT_REQUIRED"
                if approval is None:
                    approval = Approval(
                        id=uuid4(),
                        workflow_id=workflow_uuid,
                        action_id=action.id,
                        approver_id=None,
                        decision=decision,
                        comment=None,
                        decided_at=now if decision != "PENDING" else None,
                    )
                    session.add(approval)
                else:
                    approval.approver_id = None
                    approval.decision = decision
                    approval.decided_at = now if decision != "PENDING" else None

        for event in result.get("audit_events", []):
            event_id = event.get("id")
            try:
                audit_uuid = UUID(str(event_id)) if event_id else uuid4()
            except ValueError:
                audit_uuid = uuid4()
            audit = await session.get(AuditLog, audit_uuid)
            if audit is None:
                session.add(
                    AuditLog(
                        id=audit_uuid,
                        workflow_id=workflow_uuid,
                        employee_id=employee.id,
                        event_type=event.get("event_type", request.event_type.value),
                        actor="simulation",
                        action=event.get("action", "WORKFLOW_COMPLETED"),
                        details={
                            "status": event.get("status", status),
                            "execution_mode": "simulation",
                            "resource_count": len(result.get("discovered_resources", [])),
                            "action_count": len(result.get("proposed_actions", [])),
                        },
                        execution_status=event.get("status", status),
                    )
                )

        analysis = result.get("ai_analysis")
        if analysis is None and result.get("llm_advisory"):
            analysis = {
                "provider": settings.llm_provider,
                "model": settings.deepseek_model,
                "prompt_summary": "Advisory based on event type, resource metadata, and rule-based risk findings; direct identifiers excluded.",
                "advisory": result["llm_advisory"],
                "status": "COMPLETED",
            }
        if analysis:
            provider = str(analysis.get("provider") or settings.llm_provider)
            model = str(analysis.get("model") or settings.deepseek_model)
            existing_analysis = await session.scalar(
                select(AIAnalysis).where(
                    AIAnalysis.workflow_id == workflow_uuid,
                    AIAnalysis.provider == provider,
                    AIAnalysis.model == model,
                )
            )
            values = {
                "prompt_summary": str(analysis.get("prompt_summary") or "")[:1000],
                "advisory": (
                    str(analysis["advisory"])[:12000]
                    if analysis.get("advisory") is not None
                    else None
                ),
                "input_tokens": analysis.get("input_tokens"),
                "output_tokens": analysis.get("output_tokens"),
                "total_tokens": analysis.get("total_tokens"),
                "duration_ms": analysis.get("duration_ms"),
                "status": str(analysis.get("status") or "UNKNOWN"),
                "error_message": (
                    str(analysis["error_message"])[:2000]
                    if analysis.get("error_message")
                    else None
                ),
            }
            if existing_analysis is None:
                session.add(
                    AIAnalysis(
                        id=uuid4(),
                        workflow_id=workflow_uuid,
                        provider=provider,
                        model=model,
                        **values,
                    )
                )
            else:
                for field, value in values.items():
                    setattr(existing_analysis, field, value)

async def mark_workflow_failed(workflow_id: str, error_type: str) -> None:
    workflow_uuid = UUID(str(workflow_id))
    async with SessionLocal() as session, session.begin():
        workflow = await session.get(Workflow, workflow_uuid)
        if workflow is None:
            return
        workflow.status = "FAILED"
        workflow.execution_mode = "simulation"
        workflow.completed_at = datetime.now(UTC)
        workflow.state_json = {
            **(workflow.state_json or {}),
            "failure_type": error_type,
        }
