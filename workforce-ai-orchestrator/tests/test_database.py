import os
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import event, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from app.db import repository
from app.db.models import (
    AIAnalysis,
    Application,
    Approval,
    AuditLog,
    Base,
    Employee,
    Resource,
    Workflow,
    WorkflowAction,
)
from app.schemas import EventType, WorkflowRequest


@pytest_asyncio.fixture
async def isolated_repository(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with factory() as session, session.begin():
        session.add_all([
            Application(id=uuid4(), name="GitHub", provider="github"),
            Application(id=uuid4(), name="Google Workspace", provider="google_workspace"),
            Application(id=uuid4(), name="Slack", provider="slack"),
        ])

    monkeypatch.setattr(repository, "SessionLocal", factory)
    yield factory
    await engine.dispose()


def sample_request(**updates):
    values = {
        "employee_id": "EMP-DB-TEST-001",
        "email": "db-test-001@example.invalid",
        "full_name": "Amina Test",
        "event_type": EventType.ONBOARDING,
        "effective_at": datetime(2026, 11, 20, 9, tzinfo=UTC),
        "department": "Engineering",
        "job_title": "Backend Developer",
        "approval_granted": False,
        "approver_id": None,
    }
    values.update(updates)
    return WorkflowRequest(**values)


def sample_result(audit_id):
    return {
        "status": "NEEDS_APPROVAL",
        "risk_level": "LOW",
        "risk_findings": [],
        "discovered_resources": [
            {
                "provider": "github",
                "external_id": "github:db-test",
                "resource_type": "USER_ACCOUNT",
                "access_level": "STANDARD",
                "ownership_type": "PERSONAL",
                "status": "ACTIVE",
            }
        ],
        "proposed_actions": [
            {
                "action": "PROVISION_ACCESS",
                "provider": "github",
                "resource_id": "github:db-test",
                "resource_type": "USER_ACCOUNT",
                "requires_approval": True,
            }
        ],
        "execution_results": [],
        "audit_events": [
            {
                "id": audit_id,
                "event_type": "ONBOARDING",
                "status": "NEEDS_APPROVAL",
            }
        ],
        "messages": ["Approval required."],
        "ai_analysis": {
            "provider": "deepseek",
            "model": "test-model",
            "prompt_summary": "Resource metadata only; identifiers excluded.",
            "advisory": "Review identity mapping.",
            "input_tokens": 15,
            "output_tokens": 8,
            "total_tokens": 23,
            "duration_ms": 27.5,
            "status": "COMPLETED",
        },
    }


@pytest.mark.asyncio
async def test_persists_related_workflow_records_atomically_and_idempotently(
    isolated_repository,
):
    workflow_id = str(uuid4())
    audit_id = str(uuid4())
    request = sample_request()
    result = sample_result(audit_id)

    await repository.create_workflow_record(workflow_id, request)
    await repository.save_workflow_result(workflow_id, request, result)
    await repository.save_workflow_result(workflow_id, request, result)

    async with isolated_repository() as session:
        employee = await session.scalar(
            select(Employee).where(Employee.employee_number == request.employee_id)
        )
        workflow = await session.scalar(
            select(Workflow)
            .where(Workflow.id == UUID(workflow_id))
            .options(selectinload(Workflow.employee))
        )
        assert employee is not None
        assert employee.first_name == "Amina"
        assert employee.last_name == "Test"
        assert employee.employee_number == "EMP-DB-TEST-001"
        assert workflow is not None
        assert workflow.employee.id == employee.id
        assert workflow.execution_mode == "simulation"
        assert workflow.status == "NEEDS_APPROVAL"
        assert "email" not in workflow.state_json

        assert await session.scalar(select(func.count()).select_from(Resource)) == 1
        assert await session.scalar(select(func.count()).select_from(WorkflowAction)) == 1
        assert await session.scalar(select(func.count()).select_from(Approval)) == 1
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 1
        assert await session.scalar(select(func.count()).select_from(AIAnalysis)) == 1

        approval = await session.scalar(select(Approval))
        action = await session.scalar(select(WorkflowAction))
        analysis = await session.scalar(select(AIAnalysis))
        assert approval.decision == "PENDING"
        assert approval.action_id == action.id
        assert action.status == "PENDING_APPROVAL"
        assert action.requires_approval is True
        assert analysis.input_tokens == 15
        assert analysis.total_tokens == 23


@pytest.mark.asyncio
async def test_email_conflict_rolls_back_new_workflow(isolated_repository):
    first_id = str(uuid4())
    await repository.create_workflow_record(first_id, sample_request())

    with pytest.raises(repository.EmployeeEmailConflict):
        await repository.create_workflow_record(
            str(uuid4()),
            sample_request(employee_id="EMP-DB-TEST-002"),
        )

    async with isolated_repository() as session:
        assert await session.scalar(select(func.count()).select_from(Employee)) == 1
        assert await session.scalar(select(func.count()).select_from(Workflow)) == 1


@pytest.mark.asyncio
async def test_result_persistence_rolls_back_as_one_transaction(isolated_repository):
    workflow_id = str(uuid4())
    request = sample_request()
    await repository.create_workflow_record(workflow_id, request)

    invalid_result = sample_result(str(uuid4()))
    invalid_result["discovered_resources"][0]["provider"] = "unknown-provider"
    invalid_result["proposed_actions"][0]["provider"] = "unknown-provider"

    with pytest.raises(IntegrityError):
        await repository.save_workflow_result(workflow_id, request, invalid_result)

    async with isolated_repository() as session:
        workflow = await session.scalar(
            select(Workflow).where(Workflow.id == UUID(workflow_id))
        )
        assert workflow.status == "RUNNING"
        assert await session.scalar(select(func.count()).select_from(Resource)) == 0
        assert await session.scalar(select(func.count()).select_from(WorkflowAction)) == 0
        assert await session.scalar(select(func.count()).select_from(Approval)) == 0
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 0
        assert await session.scalar(select(func.count()).select_from(AIAnalysis)) == 0

@pytest.mark.postgresql
@pytest.mark.asyncio
async def test_postgresql_connection_and_schema_creation():
    database_url = os.getenv("WAO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set WAO_TEST_DATABASE_URL to an isolated PostgreSQL test database.")

    parsed_url = make_url(database_url)
    assert parsed_url.get_backend_name() == "postgresql"
    assert "test" in (parsed_url.database or "").lower(), (
        "WAO_TEST_DATABASE_URL must point to a dedicated database whose name contains 'test'."
    )

    engine = create_async_engine(database_url, pool_pre_ping=True)
    schema = f"wao_pytest_{uuid4().hex}"
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))

        async with engine.begin() as connection:
            translated = await connection.execution_options(
                schema_translate_map={None: schema}
            )
            await translated.run_sync(Base.metadata.create_all)

        async with engine.connect() as connection:
            translated = await connection.execution_options(
                schema_translate_map={None: schema}
            )

            def table_names(sync_connection):
                from sqlalchemy import inspect

                return set(inspect(sync_connection).get_table_names(schema=schema))

            names = await translated.run_sync(table_names)
        assert {
            "employees",
            "workflows",
            "resources",
            "actions",
            "approvals",
            "audit_logs",
            "ai_analyses",
        }.issubset(names)
    finally:
        async with engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()
