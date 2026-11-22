from datetime import datetime, timezone
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select

from app.db.models import Approval, AuditLog, Employee, EmployeeResource, Workflow
from app.db.session import SessionLocal
from app.schemas import WorkflowRequest


class EmployeeEmailConflict(Exception):
    """Raised when an email is already attached to a different employee ID."""


def _request_snapshot(request: WorkflowRequest) -> dict:
    return {
        "employee_id": request.employee_id,
        "email": request.email,
        "full_name": request.full_name,
        "event_type": request.event_type.value,
        "effective_at": request.effective_at.isoformat(),
        "department": request.department,
        "job_title": request.job_title,
        "approval_granted": request.approval_granted,
        "approver_id": request.approver_id,
    }


async def create_workflow_record(workflow_id: str, request: WorkflowRequest) -> None:
    async with SessionLocal() as session:
        async with session.begin():
            employee = await session.get(Employee, request.employee_id)
            email_owner = await session.scalar(
                select(Employee).where(Employee.email == request.email)
            )
            if email_owner is not None and email_owner.id != request.employee_id:
                raise EmployeeEmailConflict

            if employee is None:
                employee = Employee(
                    id=request.employee_id,
                    email=request.email,
                    full_name=request.full_name,
                    department=request.department,
                    job_title=request.job_title,
                    status="PENDING",
                )
                session.add(employee)
            else:
                employee.email = request.email
                employee.full_name = request.full_name
                employee.department = request.department
                employee.job_title = request.job_title

            session.add(
                Workflow(
                    id=workflow_id,
                    employee_id=request.employee_id,
                    workflow_type=request.event_type.value,
                    status="RUNNING",
                    state_json={"request": _request_snapshot(request)},
                )
            )


async def save_workflow_result(
    workflow_id: str, request: WorkflowRequest, result: dict
) -> None:
    async with SessionLocal() as session:
        async with session.begin():
            workflow = await session.get(Workflow, workflow_id)
            if workflow is None:
                raise LookupError("Workflow record is missing")

            workflow.status = result.get("status", "UNKNOWN")
            workflow.state_json = {
                **(workflow.state_json or {}),
                "result": jsonable_encoder(result),
            }

            for resource in result.get("discovered_resources", []):
                existing = await session.scalar(
                    select(EmployeeResource).where(
                        EmployeeResource.employee_id == request.employee_id,
                        EmployeeResource.provider == resource["provider"],
                        EmployeeResource.external_id == resource["external_id"],
                    )
                )
                values = {
                    "resource_type": resource.get("resource_type", "UNKNOWN"),
                    "access_level": resource.get("access_level", "STANDARD"),
                    "ownership_type": resource.get("ownership_type", "PERSONAL"),
                    "status": resource.get("status", "UNKNOWN"),
                    "metadata_json": jsonable_encoder(resource),
                }
                if existing is None:
                    session.add(
                        EmployeeResource(
                            id=str(uuid4()),
                            employee_id=request.employee_id,
                            provider=resource["provider"],
                            external_id=resource["external_id"],
                            **values,
                        )
                    )
                else:
                    for key, value in values.items():
                        setattr(existing, key, value)

            approval_status = (
                "PENDING" if result.get("status") == "NEEDS_APPROVAL" else "SIMULATED"
            )
            for action in result.get("proposed_actions", []):
                if not action.get("requires_approval"):
                    continue
                session.add(
                    Approval(
                        id=str(uuid4()),
                        workflow_id=workflow_id,
                        action=f"{action.get('action')}:{action.get('provider')}",
                        approver_id=request.approver_id,
                        status=approval_status,
                        decided_at=(
                            None
                            if approval_status == "PENDING"
                            else datetime.now(timezone.utc)
                        ),
                    )
                )

            for audit_event in result.get("audit_events", []):
                audit_id = audit_event.get("id") or str(uuid4())
                if await session.get(AuditLog, audit_id) is not None:
                    continue
                session.add(
                    AuditLog(
                        id=audit_id,
                        workflow_id=workflow_id,
                        actor="simulation",
                        action=audit_event.get("event_type", "WORKFLOW"),
                        result={
                            "status": result.get("status", "UNKNOWN"),
                            "execution_mode": "simulation",
                            "resource_count": len(result.get("discovered_resources", [])),
                            "action_count": len(result.get("proposed_actions", [])),
                        },
                    )
                )


async def mark_workflow_failed(workflow_id: str, error_type: str) -> None:
    async with SessionLocal() as session:
        async with session.begin():
            workflow = await session.get(Workflow, workflow_id)
            if workflow is None:
                return
            workflow.status = "FAILED"
            workflow.state_json = {
                **(workflow.state_json or {}),
                "error_type": error_type,
            }
