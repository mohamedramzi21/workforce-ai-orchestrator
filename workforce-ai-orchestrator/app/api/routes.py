import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.chatbot import process_chat_turn
from app.connectors.simulated import get_simulated_connectors
from app.core.auth import Principal, require_role
from app.core.config import settings
from app.core.observability import log_event
from app.db.assistant_read_repository import list_employees as read_employees
from app.db.models import (
    AIAnalysis,
    Approval,
    AuditLog,
    Employee,
    Workflow,
    WorkflowAction,
)
from app.db.repository import (
    EmployeeEmailConflict,
    EmployeeManagerNotFound,
    create_workflow_record,
    mark_workflow_failed,
    save_workflow_result,
)
from app.db.session import SessionLocal
from app.saas.service import active_license_resources
from app.schemas import (
    ActionRecord,
    AIAnalysisRecord,
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalRecord,
    AuditRecord,
    ChatbotTurnRequest,
    ChatbotTurnResponse,
    EmployeeRecord,
    ResourceRecord,
    StoredWorkflowRecord,
    WorkflowDetail,
    WorkflowRequest,
    WorkflowResponse,
    WorkflowStats,
)
from app.workflows.graph import workflow_graph

logger = logging.getLogger(__name__)
router = APIRouter()
_approval_role = Depends(require_role("IT", "SECURITY", "HR"))
_chat_role = Depends(require_role("HR", "IT", "SECURITY"))
_employee_read_role = Depends(require_role("HR", "IT"))
_workflow_write_role = Depends(require_role("HR", "IT"))
_workflow_read_role = Depends(require_role("HR", "IT", "SECURITY"))
_approval_read_role = Depends(require_role("HR", "IT"))
_audit_read_role = Depends(require_role("HR", "SECURITY"))


def _require_development_inspection() -> None:
    if settings.environment.lower() != "development":
        raise HTTPException(status_code=404, detail="Not found")


def _as_uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Record not found") from exc


def _employee_record(employee: Employee) -> EmployeeRecord:
    return EmployeeRecord(
        id=employee.employee_number,
        employee_number=employee.employee_number,
        first_name=employee.first_name,
        last_name=employee.last_name,
        full_name=f"{employee.first_name} {employee.last_name}".strip(),
        email=employee.email,
        department=employee.department,
        position=employee.position,
        job_title=employee.position,
        manager_employee_number=(
            employee.manager.employee_number if employee.manager else None
        ),
        hire_date=employee.hire_date,
        termination_date=employee.termination_date,
        employment_status=employee.employment_status,
        status=employee.employment_status,
        created_at=employee.created_at,
        updated_at=employee.updated_at,
    )


def _workflow_record(workflow: Workflow) -> StoredWorkflowRecord:
    return StoredWorkflowRecord(
        id=str(workflow.id),
        employee_id=workflow.employee.employee_number,
        workflow_type=workflow.event_type,
        event_type=workflow.event_type,
        status=workflow.status,
        risk_level=workflow.risk_level,
        execution_mode=workflow.execution_mode,
        started_at=workflow.started_at,
        completed_at=workflow.completed_at,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
    )


def _workflow_detail(workflow: Workflow) -> WorkflowDetail:
    employee_number = workflow.employee.employee_number
    return WorkflowDetail(
        **_workflow_record(workflow).model_dump(),
        risk_findings=workflow.risk_findings or [],
        resources=[
            ResourceRecord(
                id=str(item.id),
                employee_id=employee_number,
                workflow_id=str(item.workflow_id) if item.workflow_id else None,
                provider=item.provider,
                external_id=item.external_id,
                resource_type=item.resource_type,
                access_level=item.access_level,
                ownership_type=item.ownership_type,
                status=item.status,
                discovered_at=item.discovered_at,
            )
            for item in workflow.resources
            if item.workflow_id == workflow.id
        ],
        actions=[
            ActionRecord(
                id=str(item.id),
                workflow_id=str(item.workflow_id),
                resource_id=str(item.resource_id) if item.resource_id else None,
                action_type=item.action_type,
                status=item.status,
                requires_approval=item.requires_approval,
                execution_result=item.execution_result or {},
                created_at=item.created_at,
                executed_at=item.executed_at,
            )
            for item in workflow.actions
        ],
        approvals=[
            ApprovalRecord(
                id=str(item.id),
                workflow_id=str(item.workflow_id),
                action_id=str(item.action_id) if item.action_id else None,
                approver_id=item.approver_id,
                decision=item.decision,
                comment=item.comment,
                decided_at=item.decided_at,
                created_at=item.created_at,
            )
            for item in workflow.approvals
        ],
        audit_logs=[
            AuditRecord(
                id=str(item.id),
                workflow_id=str(item.workflow_id),
                employee_id=employee_number,
                event_type=item.event_type,
                actor=item.actor,
                action=item.action,
                details=item.details or {},
                timestamp=item.timestamp,
                execution_status=item.execution_status,
            )
            for item in workflow.audit_logs
        ],
        ai_analyses=[
            AIAnalysisRecord(
                id=str(item.id),
                workflow_id=str(item.workflow_id),
                provider=item.provider,
                model=item.model,
                prompt_summary=item.prompt_summary,
                advisory=item.advisory,
                input_tokens=item.input_tokens,
                output_tokens=item.output_tokens,
                total_tokens=item.total_tokens,
                duration_ms=item.duration_ms,
                status=item.status,
                error_message=item.error_message,
                created_at=item.created_at,
            )
            for item in workflow.ai_analyses
        ],
    )


def _action_record(item: WorkflowAction) -> ActionRecord:
    return ActionRecord(
        id=str(item.id),
        workflow_id=str(item.workflow_id),
        resource_id=str(item.resource_id) if item.resource_id else None,
        action_type=item.action_type,
        status=item.status,
        requires_approval=item.requires_approval,
        execution_result=item.execution_result or {},
        created_at=item.created_at,
        executed_at=item.executed_at,
    )


def _audit_record(item: AuditLog) -> AuditRecord:
    return AuditRecord(
        id=str(item.id),
        workflow_id=str(item.workflow_id),
        employee_id=str(item.employee_id),
        event_type=item.event_type,
        actor=item.actor,
        action=item.action,
        details=item.details or {},
        timestamp=item.timestamp,
        execution_status=item.execution_status,
    )


@router.post("/chat", response_model=ChatbotTurnResponse)
async def chatbot_turn(
    request: ChatbotTurnRequest,
    principal: Principal = _chat_role,
) -> ChatbotTurnResponse:
    """Answer a WAO question or prepare an unconfirmed workflow draft."""
    try:
        return await process_chat_turn(request, principal)
    except HTTPException:
        raise
    except Exception as exc:
        # Do not log conversation text or employee fields; model errors can contain prompt data.
        log_event(
            logger,
            "chatbot.turn.failed",
            level=logging.WARNING,
            error_type=type(exc).__name__,
            http_status=getattr(exc, "status_code", None),
        )
        detail = "Assistant indisponible."
        if settings.environment.lower() == "development":
            detail = (
                f"Assistant indisponible ({type(exc).__name__}). "
                "Vérifiez la configuration DeepSeek et réessayez."
            )
        raise HTTPException(
            status_code=503,
            detail=detail,
        ) from exc


@router.get("/employees", response_model=list[EmployeeRecord])
async def list_employees(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: Principal = _employee_read_role,
):
    _require_development_inspection()
    employees = await read_employees(limit=limit, offset=offset)
    return [_employee_record(employee) for employee in employees]


@router.get("/workflows", response_model=list[StoredWorkflowRecord])
async def list_workflows(
    status: str | None = None,
    event_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: Principal = _workflow_read_role,
):
    _require_development_inspection()
    statement = select(Workflow).options(selectinload(Workflow.employee))
    if status:
        statement = statement.where(Workflow.status == status)
    if event_type:
        statement = statement.where(Workflow.event_type == event_type)
    statement = statement.order_by(Workflow.created_at.desc()).limit(limit).offset(offset)
    async with SessionLocal() as session:
        rows = await session.scalars(statement)
        return [_workflow_record(workflow) for workflow in rows.all()]


@router.get("/workflows/{workflow_id}", response_model=WorkflowDetail)
async def get_workflow(workflow_id: str, _: Principal = _workflow_read_role):
    _require_development_inspection()
    workflow_uuid = _as_uuid(workflow_id)
    statement = (
        select(Workflow)
        .where(Workflow.id == workflow_uuid)
        .options(
            selectinload(Workflow.employee),
            selectinload(Workflow.resources),
            selectinload(Workflow.actions),
            selectinload(Workflow.approvals),
            selectinload(Workflow.audit_logs),
            selectinload(Workflow.ai_analyses),
        )
    )
    async with SessionLocal() as session:
        workflow = await session.scalar(statement)
        if workflow is None:
            raise HTTPException(status_code=404, detail="Workflow not found")
        return _workflow_detail(workflow)


@router.get("/approvals/pending", response_model=list[ApprovalRecord])
async def list_pending_approvals(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: Principal = _approval_read_role,
):
    _require_development_inspection()
    async with SessionLocal() as session:
        rows = await session.scalars(
            select(Approval)
            .where(Approval.decision == "PENDING")
            .order_by(Approval.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return [
            ApprovalRecord(
                id=str(item.id),
                workflow_id=str(item.workflow_id),
                action_id=str(item.action_id) if item.action_id else None,
                approver_id=item.approver_id,
                decision=item.decision,
                comment=item.comment,
                decided_at=item.decided_at,
                created_at=item.created_at,
            )
            for item in rows.all()
        ]


@router.get("/workflows/{workflow_id}/actions", response_model=list[ActionRecord])
async def list_workflow_actions(
    workflow_id: str,
    _: Principal = _workflow_read_role,
):
    _require_development_inspection()
    async with SessionLocal() as session:
        workflow = await session.get(Workflow, _as_uuid(workflow_id))
        if workflow is None:
            raise HTTPException(status_code=404, detail="Workflow not found")
        rows = await session.scalars(
            select(WorkflowAction)
            .where(WorkflowAction.workflow_id == workflow.id)
            .order_by(WorkflowAction.created_at)
        )
        return [_action_record(item) for item in rows.all()]


@router.get("/workflows/{workflow_id}/audits", response_model=list[AuditRecord])
async def list_workflow_audits(
    workflow_id: str,
    _: Principal = _audit_read_role,
):
    _require_development_inspection()
    async with SessionLocal() as session:
        workflow = await session.get(Workflow, _as_uuid(workflow_id))
        if workflow is None:
            raise HTTPException(status_code=404, detail="Workflow not found")
        rows = await session.scalars(
            select(AuditLog)
            .where(AuditLog.workflow_id == workflow.id)
            .order_by(AuditLog.timestamp)
        )
        employee = await session.get(Employee, workflow.employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="Employee not found")
        return [
            AuditRecord(
                id=str(item.id),
                workflow_id=str(item.workflow_id),
                employee_id=employee.employee_number,
                event_type=item.event_type,
                actor=item.actor,
                action=item.action,
                details=item.details or {},
                timestamp=item.timestamp,
                execution_status=item.execution_status,
            )
            for item in rows.all()
        ]


@router.get("/stats", response_model=WorkflowStats)
async def get_stats(_: Principal = _workflow_read_role):
    _require_development_inspection()
    async with SessionLocal() as session:
        total = await session.scalar(select(func.count()).select_from(Workflow))
        statuses = await session.execute(
            select(Workflow.status, func.count()).group_by(Workflow.status)
        )
        event_types = await session.execute(
            select(Workflow.event_type, func.count()).group_by(Workflow.event_type)
        )
        pending = await session.scalar(
            select(func.count()).select_from(Approval).where(Approval.decision == "PENDING")
        )
        action_count = await session.scalar(select(func.count()).select_from(WorkflowAction))
        audit_count = await session.scalar(select(func.count()).select_from(AuditLog))
        ai_count = await session.scalar(select(func.count()).select_from(AIAnalysis))
        input_tokens = await session.scalar(
            select(func.coalesce(func.sum(AIAnalysis.input_tokens), 0))
        )
        output_tokens = await session.scalar(
            select(func.coalesce(func.sum(AIAnalysis.output_tokens), 0))
        )
        total_tokens = await session.scalar(
            select(func.coalesce(func.sum(AIAnalysis.total_tokens), 0))
        )
    return WorkflowStats(
        total_workflows=total or 0,
        by_status={key: count for key, count in statuses.all()},
        by_event_type={key: count for key, count in event_types.all()},
        pending_approvals=pending or 0,
        total_actions=action_count or 0,
        total_audits=audit_count or 0,
        ai_analyses=ai_count or 0,
        ai_input_tokens=input_tokens or 0,
        ai_output_tokens=output_tokens or 0,
        ai_total_tokens=total_tokens or 0,
    )


@router.post("/approvals/{approval_id}/decision", response_model=ApprovalDecisionResponse)
async def decide_workflow_approval(
    approval_id: UUID,
    request: ApprovalDecisionRequest,
    principal: Principal = _approval_role,
):
    now = datetime.now(UTC)
    async with SessionLocal() as session, session.begin():
        approval = await session.get(Approval, approval_id)
        if approval is None:
            raise HTTPException(status_code=404, detail="Approbation introuvable.")
        if approval.decision != "PENDING":
            raise HTTPException(status_code=409, detail="Cette approbation a deja ete traitee.")
        workflow = await session.get(Workflow, approval.workflow_id)
        if workflow is None:
            raise HTTPException(status_code=404, detail="Workflow introuvable.")
        employee = await session.get(Employee, workflow.employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="Employe introuvable.")

        decision = "APPROVED" if request.decision == "APPROVE" else "REJECTED"
        approval.decision = decision
        approval.approver_id = principal.user_id
        approval.comment = request.comment
        approval.decided_at = now
        if approval.action_id:
            action = await session.get(WorkflowAction, approval.action_id)
            if action is not None:
                action.status = decision

        session.add(
            AuditLog(
                id=uuid4(),
                workflow_id=workflow.id,
                employee_id=employee.id,
                event_type=workflow.event_type,
                actor=principal.user_id,
                action=f"APPROVAL_{decision}",
                details={"approval_id": str(approval.id), "action_id": str(approval.action_id) if approval.action_id else None},
                timestamp=now,
                execution_status=decision,
            )
        )
        await session.flush()
        all_approvals = list(
            (
                await session.scalars(
                    select(Approval).where(Approval.workflow_id == workflow.id)
                )
            ).all()
        )
        if all_approvals and all(item.decision != "PENDING" for item in all_approvals):
            if any(item.decision == "REJECTED" for item in all_approvals):
                workflow.status = "REJECTED"
                workflow.completed_at = now
            else:
                actions = list(
                    (
                        await session.scalars(
                            select(WorkflowAction)
                            .where(WorkflowAction.workflow_id == workflow.id)
                            .options(selectinload(WorkflowAction.resource))
                        )
                    ).all()
                )
                connectors = {
                    connector.provider: connector for connector in get_simulated_connectors()
                }
                for action in actions:
                    resource = action.resource
                    if resource is None:
                        continue
                    simulation_action = {
                        "action": action.action_type,
                        "provider": resource.provider,
                        "resource_id": resource.external_id,
                    }
                    if action.action_type in {"RECLAIM_LICENSE", "REVIEW_LICENSE"}:
                        result = {
                            **simulation_action,
                            "mode": "simulation",
                            "status": "SIMULATED",
                        }
                    else:
                        connector = connectors.get(resource.provider)
                        if connector is None:
                            continue
                        result = await connector.simulate_action(simulation_action)
                    action.execution_result = result
                    action.status = "SIMULATED"
                    action.executed_at = now
                workflow.status = "SIMULATION_VERIFIED"
                workflow.completed_at = now
                session.add(
                    AuditLog(
                        id=uuid4(),
                        workflow_id=workflow.id,
                        employee_id=employee.id,
                        event_type=workflow.event_type,
                        actor="simulation",
                        action="APPROVED_ACTIONS_SIMULATED",
                        details={"action_count": len(actions), "external_changes": False},
                        timestamp=now,
                        execution_status="SIMULATED",
                    )
                )
        await session.flush()
        await session.refresh(approval)
        return ApprovalDecisionResponse(
            approval=ApprovalRecord(
                id=str(approval.id),
                workflow_id=str(approval.workflow_id),
                action_id=str(approval.action_id) if approval.action_id else None,
                approver_id=approval.approver_id,
                decision=approval.decision,
                comment=approval.comment,
                decided_at=approval.decided_at,
                created_at=approval.created_at,
            ),
            workflow_status=workflow.status,
            execution_mode="simulation",
        )


@router.post("/workflows", response_model=WorkflowResponse)
async def run_workflow(
    request: WorkflowRequest,
    _: Principal = _workflow_write_role,
):
    workflow_id = str(uuid4())
    started_at = perf_counter()

    try:
        await create_workflow_record(workflow_id, request)
    except EmployeeEmailConflict as exc:
        raise HTTPException(
            status_code=409,
            detail="That email is already associated with another employee number.",
        ) from exc
    except EmployeeManagerNotFound as exc:
        raise HTTPException(
            status_code=422,
            detail="The supplied manager employee number does not exist.",
        ) from exc
    except Exception as exc:
        log_event(
            logger,
            "workflow.persistence_failed",
            level=logging.ERROR,
            workflow_id=workflow_id,
            stage="start",
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Could not create workflow record; workflow_id={workflow_id}",
        ) from exc

    log_event(
        logger,
        "workflow.started",
        workflow_id=workflow_id,
        event_type=request.event_type.value,
    )

    license_resources = (
        await active_license_resources(request.employee_id)
        if request.event_type.value == "OFFBOARDING"
        else []
    )

    initial_state = {
        "workflow_id": workflow_id,
        "employee_id": request.employee_id,
        "email": request.email,
        "full_name": request.full_name,
        "event_type": request.event_type.value,
        "effective_at": request.effective_at.isoformat(),
        "department": request.department,
        "job_title": request.job_title,
        "approval_granted": False,
        "approver_id": None,
        "license_resources": license_resources,
        "messages": [],
    }

    try:
        result = await workflow_graph.ainvoke(
            initial_state,
            config={
                "run_name": "wao.workflow",
                "tags": ["wao", "workflow", "simulation", request.event_type.value.lower()],
                "metadata": {
                    "component": "workforce-workflow",
                    "event_type": request.event_type.value,
                    "execution_mode": "simulation",
                },
            },
        )
    except Exception as exc:
        try:
            await mark_workflow_failed(workflow_id, type(exc).__name__)
        except Exception as persistence_error:  # noqa: BLE001 -- retain and report the original workflow failure.
            log_event(
                logger,
                "workflow.failure_persistence_failed",
                level=logging.ERROR,
                workflow_id=workflow_id,
                error_type=type(persistence_error).__name__,
            )
        log_event(
            logger,
            "workflow.failed",
            level=logging.ERROR,
            workflow_id=workflow_id,
            event_type=request.event_type.value,
            duration_ms=round((perf_counter() - started_at) * 1000, 2),
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Workflow failed; workflow_id={workflow_id}",
        ) from exc

    try:
        await save_workflow_result(workflow_id, request, result)
    except Exception as exc:
        try:
            await mark_workflow_failed(workflow_id, type(exc).__name__)
        except Exception as persistence_error:  # noqa: BLE001 -- report secondary status persistence failure.
            log_event(
                logger,
                "workflow.failure_persistence_failed",
                level=logging.ERROR,
                workflow_id=workflow_id,
                error_type=type(persistence_error).__name__,
            )
        log_event(
            logger,
            "workflow.persistence_failed",
            level=logging.ERROR,
            workflow_id=workflow_id,
            stage="result",
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Workflow result could not be saved; workflow_id={workflow_id}",
        ) from exc

    log_event(
        logger,
        "workflow.completed",
        workflow_id=workflow_id,
        event_type=request.event_type.value,
        status=result.get("status", "UNKNOWN"),
        duration_ms=round((perf_counter() - started_at) * 1000, 2),
        action_count=len(result.get("proposed_actions", [])),
        execution_count=len(result.get("execution_results", [])),
    )

    async with SessionLocal() as session:
        approval_rows = (
            await session.scalars(
                select(Approval).where(Approval.workflow_id == UUID(workflow_id))
            )
        ).all()
    approval_records = [
        ApprovalRecord(
            id=str(item.id),
            workflow_id=str(item.workflow_id),
            action_id=str(item.action_id) if item.action_id else None,
            approver_id=item.approver_id,
            decision=item.decision,
            comment=item.comment,
            decided_at=item.decided_at,
            created_at=item.created_at,
        )
        for item in approval_rows
    ]

    return WorkflowResponse(
        workflow_id=workflow_id,
        status=result.get("status", "UNKNOWN"),
        event_type=request.event_type.value,
        employee_id=request.employee_id,
        email=request.email,
        full_name=request.full_name,
        effective_at=request.effective_at,
        department=request.department,
        job_title=request.job_title,
        approval_granted=False,
        approver_id=None,
        approvals=approval_records,
        discovered_resources=result.get("discovered_resources", []),
        proposed_actions=result.get("proposed_actions", []),
        execution_results=result.get("execution_results", []),
        risk_findings=result.get("risk_findings", []),
        risk_level=result.get("risk_level", "LOW"),
        audit_events=result.get("audit_events", []),
        messages=result.get("messages", []),
        llm_advisory=result.get("llm_advisory"),
    )
