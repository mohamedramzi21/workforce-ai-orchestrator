from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.agents.state import WorkflowState
from app.core.auth import Principal, require_role
from app.db.models import Application, Employee, LicenseAssignment, SpendRecord, Subscription
from app.db.repository import create_workflow_record, save_workflow_result
from app.db.session import SessionLocal
from app.saas.schemas import (
    ApplicationCreate,
    ApplicationDetail,
    ApplicationRecord,
    LicenseAssignmentCreate,
    LicenseAssignmentRecord,
    RenewalRecord,
    SanctionStatus,
    SpendRecordCreate,
    SpendRecordItem,
    SpendSummary,
    SubscriptionCreate,
    SubscriptionRecord,
    UnusedLicenseRecord,
)
from app.saas.service import (
    active_license_resources,
    application_detail,
    get_spend_summary,
    list_renewals,
    list_unused_licenses,
)
from app.schemas import EventType, WorkflowRequest
from app.workflows.graph import workflow_graph

router = APIRouter(prefix="/saas", tags=["saas"])
_read_role = Depends(require_role("IT", "SECURITY", "FINANCE"))
_write_role = Depends(require_role("IT", "SECURITY"))


def _application_record(application: Application) -> ApplicationRecord:
    return ApplicationRecord(
        id=application.id,
        name=application.name,
        provider=application.provider,
        category=application.category,
        publisher=application.publisher,
        sanction_status=cast(SanctionStatus, application.sanction_status),
        owner=application.owner,
        created_at=application.created_at,
    )


@router.get("/applications", response_model=list[ApplicationRecord])
async def list_applications(
    category: str | None = None,
    sanction_status: str | None = None,
    _: Principal = _read_role,
):
    async with SessionLocal() as session:
        statement = select(Application).order_by(Application.name)
        if category:
            statement = statement.where(Application.category == category.upper())
        if sanction_status:
            statement = statement.where(Application.sanction_status == sanction_status.upper())
        applications = (await session.scalars(statement)).all()
        return [_application_record(application) for application in applications]


@router.post(
    "/applications",
    response_model=ApplicationRecord,
    status_code=status.HTTP_201_CREATED,
)
async def create_application(
    request: ApplicationCreate,
    _: Principal = _write_role,
):
    async with SessionLocal() as session, session.begin():
        existing = await session.scalar(
            select(Application).where(Application.provider == request.provider)
        )
        if existing:
            raise HTTPException(status_code=409, detail="Cette application existe déjà.")
        application = Application(id=uuid4(), **request.model_dump())
        session.add(application)
        await session.flush()
        await session.refresh(application)
        return _application_record(application)


@router.get("/applications/{application_id}", response_model=ApplicationDetail)
async def get_application(application_id: UUID, _: Principal = _read_role):
    application = await application_detail(application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application introuvable.")
    return ApplicationDetail(
        **_application_record(application).model_dump(),
        subscriptions=[
            SubscriptionRecord.model_validate(subscription, from_attributes=True)
            for subscription in application.subscriptions
        ],
        licenses=[
            LicenseAssignmentRecord(
                id=assignment.id,
                application_id=application.id,
                application_name=application.name,
                employee_number=assignment.employee.employee_number,
                department=assignment.employee.department,
                last_activity_at=assignment.last_activity_at,
                status=assignment.status,
                created_at=assignment.created_at,
            )
            for assignment in application.license_assignments
        ],
        spend_records=[
            SpendRecordItem.model_validate(record, from_attributes=True)
            for record in application.spend_records
        ],
    )


@router.post(
    "/applications/{application_id}/subscriptions",
    response_model=SubscriptionRecord,
    status_code=status.HTTP_201_CREATED,
)
async def create_subscription(
    application_id: UUID,
    request: SubscriptionCreate,
    _: Principal = _write_role,
):
    async with SessionLocal() as session, session.begin():
        application = await session.get(Application, application_id)
        if application is None:
            raise HTTPException(status_code=404, detail="Application introuvable.")
        subscription = Subscription(
            id=uuid4(), application_id=application.id, **request.model_dump()
        )
        session.add(subscription)
        await session.flush()
        await session.refresh(subscription)
        return SubscriptionRecord.model_validate(subscription, from_attributes=True)


@router.post(
    "/applications/{application_id}/licenses",
    response_model=LicenseAssignmentRecord,
    status_code=status.HTTP_201_CREATED,
)
async def assign_license(
    application_id: UUID,
    request: LicenseAssignmentCreate,
    _: Principal = _write_role,
):
    async with SessionLocal() as session, session.begin():
        application = await session.get(Application, application_id)
        employee = await session.scalar(
            select(Employee).where(Employee.employee_number == request.employee_number)
        )
        if application is None or employee is None:
            raise HTTPException(status_code=404, detail="Application ou employé introuvable.")
        existing = await session.scalar(
            select(LicenseAssignment).where(
                LicenseAssignment.application_id == application.id,
                LicenseAssignment.employee_id == employee.id,
            )
        )
        if existing:
            raise HTTPException(status_code=409, detail="Une licence est déjà attribuée.")
        assignment = LicenseAssignment(
            id=uuid4(),
            application_id=application.id,
            employee_id=employee.id,
            last_activity_at=request.last_activity_at,
            status="ACTIVE",
        )
        session.add(assignment)
        await session.flush()
        return LicenseAssignmentRecord(
            id=assignment.id,
            application_id=application.id,
            application_name=application.name,
            employee_number=employee.employee_number,
            department=employee.department,
            last_activity_at=assignment.last_activity_at,
            status=assignment.status,
            created_at=assignment.created_at,
        )


@router.post(
    "/applications/{application_id}/spend",
    response_model=SpendRecordItem,
    status_code=status.HTTP_201_CREATED,
)
async def add_spend_record(
    application_id: UUID,
    request: SpendRecordCreate,
    _: Principal = _write_role,
):
    async with SessionLocal() as session, session.begin():
        application = await session.get(Application, application_id)
        if application is None:
            raise HTTPException(status_code=404, detail="Application introuvable.")
        record = SpendRecord(
            id=uuid4(), application_id=application_id, **request.model_dump()
        )
        session.add(record)
        await session.flush()
        await session.refresh(record)
        return SpendRecordItem.model_validate(record, from_attributes=True)


@router.get("/renewals", response_model=list[RenewalRecord])
async def renewals(
    within_days: int = Query(default=30, ge=30, le=90),
    _: Principal = _read_role,
):
    if within_days not in {30, 60, 90}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="within_days must be one of 30, 60 or 90",
        )
    return await list_renewals(within_days)


@router.get("/licenses/unused", response_model=list[UnusedLicenseRecord])
async def unused_licenses(
    inactive_days: int = Query(default=90, ge=1, le=3650),
    _: Principal = _read_role,
):
    return await list_unused_licenses(inactive_days)


@router.get("/spend/summary", response_model=SpendSummary)
async def spend_summary(_: Principal = _read_role):
    return await get_spend_summary()


@router.post("/licenses/unused/review-workflows")
async def create_unused_license_review_workflows(
    inactive_days: int = Query(default=90, ge=1, le=3650),
    _: Principal = _write_role,
):
    candidates = await list_unused_licenses(inactive_days)
    created = []
    for candidate in candidates:
        employee_number = candidate["employee_number"]
        resources = await active_license_resources(employee_number)
        target_resource = next(
            (
                resource for resource in resources
                if resource["metadata"]["license_assignment_id"]
                == str(candidate["assignment_id"])
            ),
            None,
        )
        if target_resource is None:
            continue
        request = WorkflowRequest(
            employee_id=employee_number,
            email=candidate["employee_email"],
            full_name=candidate["employee_name"],
            event_type=EventType.LICENSE_REVIEW,
            effective_at=datetime.now(UTC),
            department=candidate["department"],
            job_title=candidate["employee_position"],
            approval_granted=False,
        )
        workflow_id = str(uuid4())
        await create_workflow_record(workflow_id, request)
        state: WorkflowState = {
            "workflow_id": workflow_id,
            "employee_id": employee_number,
            "email": request.email,
            "full_name": request.full_name,
            "event_type": EventType.LICENSE_REVIEW.value,
            "effective_at": request.effective_at.isoformat(),
            "department": request.department,
            "job_title": request.job_title,
            "approval_granted": False,
            "license_resources": [target_resource],
            "messages": [],
        }
        result = await workflow_graph.ainvoke(
            state,
            config={
                "run_name": "wao.license_review",
                "tags": ["wao", "saas", "license-review", "simulation"],
                "metadata": {"component": "license-review", "execution_mode": "simulation"},
            },
        )
        await save_workflow_result(workflow_id, request, result)
        created.append(
            {
                "workflow_id": workflow_id,
                "employee_id": employee_number,
                "application_name": candidate["application_name"],
                "status": result.get("status", "UNKNOWN"),
                "action": "REVIEW_LICENSE",
                "requires_approval": True,
            }
        )
    return created
