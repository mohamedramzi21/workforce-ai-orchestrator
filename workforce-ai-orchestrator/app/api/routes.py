import logging
from time import perf_counter
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.core.config import settings
from app.core.observability import log_event
from app.db.models import Employee, Workflow
from app.db.repository import (
    EmployeeEmailConflict,
    create_workflow_record,
    mark_workflow_failed,
    save_workflow_result,
)
from app.db.session import SessionLocal
from app.schemas import (
    EmployeeRecord,
    StoredWorkflowRecord,
    WorkflowRequest,
    WorkflowResponse,
)
from app.workflows.graph import workflow_graph

logger = logging.getLogger(__name__)
router = APIRouter()


def _require_development_inspection() -> None:
    if settings.environment.lower() != "development":
        raise HTTPException(status_code=404, detail="Not found")


@router.get("/employees", response_model=list[EmployeeRecord])
async def list_employees(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    _require_development_inspection()
    async with SessionLocal() as session:
        result = await session.scalars(
            select(Employee)
            .order_by(Employee.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.all())


@router.get("/workflows/{workflow_id}", response_model=StoredWorkflowRecord)
async def get_workflow(workflow_id: str):
    _require_development_inspection()
    async with SessionLocal() as session:
        workflow = await session.get(Workflow, workflow_id)
        if workflow is None:
            raise HTTPException(status_code=404, detail="Workflow not found")
        return workflow


@router.post("/workflows", response_model=WorkflowResponse)
async def run_workflow(request: WorkflowRequest):
    workflow_id = str(uuid4())
    started_at = perf_counter()

    try:
        await create_workflow_record(workflow_id, request)
    except EmployeeEmailConflict as exc:
        raise HTTPException(
            status_code=409,
            detail="That email is already associated with another employee ID.",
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

    initial_state = {
        "workflow_id": workflow_id,
        "employee_id": request.employee_id,
        "email": request.email,
        "full_name": request.full_name,
        "event_type": request.event_type.value,
        "effective_at": request.effective_at.isoformat(),
        "department": request.department,
        "job_title": request.job_title,
        "approval_granted": request.approval_granted,
        "approver_id": request.approver_id,
        "messages": [],
    }

    try:
        result = await workflow_graph.ainvoke(initial_state)
    except Exception as exc:
        try:
            await mark_workflow_failed(workflow_id, type(exc).__name__)
        except Exception as persistence_error:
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
        except Exception:
            pass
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

    return WorkflowResponse(
        workflow_id=workflow_id,
        status=result.get("status", "UNKNOWN"),
        event_type=request.event_type.value,
        employee_id=request.employee_id,
        discovered_resources=result.get("discovered_resources", []),
        proposed_actions=result.get("proposed_actions", []),
        execution_results=result.get("execution_results", []),
        risk_findings=result.get("risk_findings", []),
        messages=result.get("messages", []),
        llm_advisory=result.get("llm_advisory"),
    )
