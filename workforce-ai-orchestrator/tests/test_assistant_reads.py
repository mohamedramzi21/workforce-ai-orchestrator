import json
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import chatbot
from app.api.routes import router
from app.core import auth
from app.core.auth import Principal
from app.core.config import settings
from app.core.observability import configure_langsmith_tracing
from app.db import assistant_memory_repository
from app.db import assistant_read_repository
from app.db.models import AssistantMemory, Approval, AuditLog, Base, Employee, Resource, Workflow


@pytest.fixture
async def assistant_app(tmp_path, monkeypatch):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'assistant-reads.sqlite'}",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    ramzi = Employee(
        id=uuid4(), employee_number="EMP-RAMZI-01", first_name="Ramzi",
        last_name="Hamadi", email="ramzi.hamadi@example.invalid", department="IT",
        position="Engineer", employment_status="ACTIVE",
    )
    ramzi_other = Employee(
        id=uuid4(), employee_number="EMP-RAMZI-02", first_name="Ramzi",
        last_name="Diallo", email="ramzi.diallo@example.invalid", department="HR",
        position="Analyst", employment_status="ACTIVE",
    )
    inactive = Employee(
        id=uuid4(), employee_number="EMP-AMINA-01", first_name="Amina",
        last_name="Test", email="amina.test@example.invalid", department="IT",
        position="Developer", employment_status="INACTIVE",
    )
    workflow = Workflow(
        id=uuid4(), employee_id=ramzi.id, event_type="ONBOARDING", status="NEEDS_APPROVAL",
        risk_level="LOW", execution_mode="simulation", created_at=datetime.now(UTC),
    )
    async with factory() as session, session.begin():
        session.add_all([ramzi, ramzi_other, inactive, workflow])
        await session.flush()
        session.add_all([
            Resource(
                id=uuid4(), employee_id=ramzi.id, workflow_id=workflow.id,
                provider="github", external_id="github:ramzi", resource_type="USER_ACCOUNT",
                access_level="STANDARD", ownership_type="PERSONAL", status="ACTIVE",
            ),
            Resource(
                id=uuid4(), employee_id=ramzi.id, workflow_id=workflow.id,
                provider="slack", external_id="slack:ramzi", resource_type="USER_ACCOUNT",
                access_level="STANDARD", ownership_type="PERSONAL", status="ACTIVE",
            ),
            Resource(
                id=uuid4(), employee_id=ramzi.id, workflow_id=workflow.id,
                provider="google_workspace", external_id="google_workspace:ramzi",
                resource_type="USER_ACCOUNT", access_level="STANDARD",
                ownership_type="PERSONAL", status="ACTIVE",
            ),
            Resource(
                id=uuid4(), employee_id=ramzi.id, workflow_id=workflow.id,
                provider="notion", external_id="notion:ramzi", resource_type="USER_ACCOUNT",
                access_level="STANDARD", ownership_type="PERSONAL", status="ACTIVE",
            ),
            Approval(
                id=uuid4(), workflow_id=workflow.id, decision="PENDING",
                approver_id=None, comment=None,
            ),
        ])

    monkeypatch.setattr(assistant_read_repository, "SessionLocal", factory)
    monkeypatch.setattr(assistant_memory_repository, "SessionLocal", factory)
    monkeypatch.setattr(settings, "environment", "development")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[auth.current_principal] = lambda: Principal(
        user_id="hr.reader", roles=frozenset({"HR", "IT", "SECURITY"})
    )
    yield app, factory, ramzi
    await engine.dispose()


def install_lookup_model(monkeypatch, tool: str, **arguments):
    extraction = {
        "intent": "LOOKUP",
        "reply": "Je consulte les informations autorisees.",
        "lookup": {"tool": tool, **arguments},
    }

    def respond(prompt):
        rendered = prompt.to_string()
        if "Nouveau message utilisateur" in rendered:
            return AIMessage(content=json.dumps(extraction))
        return AIMessage(content="Voici les resultats de la consultation.")

    monkeypatch.setattr(chatbot, "get_chat_model", lambda: RunnableLambda(respond))


def post_chat(
    app,
    message: str,
    headers: dict[str, str] | None = None,
    draft: dict | None = None,
    history: list[dict] | None = None,
):
    with TestClient(app) as client:
        return client.post(
            "/chat",
            json={
                "message": message,
                "draft": draft or {"workflow_intent": False},
                "history": history or [],
            },
            headers=headers or {},
        )


@pytest.mark.asyncio
async def test_assistant_searches_employee_by_number_and_writes_only_access_audit(
    assistant_app, monkeypatch
):
    app, factory, ramzi = assistant_app
    install_lookup_model(monkeypatch, "EMPLOYEE_PROFILE", employee_number=ramzi.employee_number)

    async with factory() as session:
        before_employees = await session.scalar(select(func.count()).select_from(Employee))
        before_workflows = await session.scalar(select(func.count()).select_from(Workflow))
        before_resources = await session.scalar(select(func.count()).select_from(Resource))
        before_approvals = await session.scalar(select(func.count()).select_from(Approval))

    response = post_chat(app, "Donne-moi les informations de Ramzi.")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["intent"] == "LOOKUP"
    assert body["read_result"]["rows"][0][0] == "EMP-RAMZI-01"
    assert body["read_result"]["rows"][0][2] == "ramzi.hamadi@example.invalid"

    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(Employee)) == before_employees
        assert await session.scalar(select(func.count()).select_from(Workflow)) == before_workflows
        assert await session.scalar(select(func.count()).select_from(Resource)) == before_resources
        assert await session.scalar(select(func.count()).select_from(Approval)) == before_approvals
        access_audits = list((await session.scalars(select(AuditLog))).all())
    assert len(access_audits) == 1
    assert access_audits[0].workflow_id is None
    assert access_audits[0].employee_id == ramzi.id
    assert access_audits[0].actor == "hr.reader"
    assert access_audits[0].action == "ASSISTANT_READ_EMPLOYEE_PROFILE"


@pytest.mark.asyncio
async def test_assistant_searches_employee_by_email(assistant_app, monkeypatch):
    app, _factory, _ramzi = assistant_app
    install_lookup_model(monkeypatch, "EMPLOYEE_PROFILE", email="RAMZI.HAMADI@example.invalid")
    response = post_chat(app, "Donne-moi la fiche liee a cette adresse.")
    assert response.status_code == 200
    assert response.json()["read_result"]["rows"][0][0] == "EMP-RAMZI-01"


@pytest.mark.asyncio
async def test_assistant_reports_missing_employee_without_changing_business_rows(
    assistant_app, monkeypatch
):
    app, factory, _ramzi = assistant_app
    install_lookup_model(monkeypatch, "EMPLOYEE_PROFILE", employee_number="EMP-DOES-NOT-EXIST")
    response = post_chat(app, "Donne-moi la fiche EMP-DOES-NOT-EXIST.")
    assert response.status_code == 200
    assert response.json()["read_result"]["kind"] == "NOT_FOUND"
    assert response.json()["read_result"]["total"] == 0
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(Employee)) == 3
        assert await session.scalar(select(func.count()).select_from(Workflow)) == 1


@pytest.mark.asyncio
async def test_name_search_returns_limited_candidates_when_ambiguous(assistant_app, monkeypatch):
    app, factory, _ramzi = assistant_app
    install_lookup_model(monkeypatch, "EMPLOYEE_PROFILE", name="Ramzi Hamadi")
    exact_name = post_chat(app, "Donne-moi la fiche de Ramzi Hamadi.")
    assert exact_name.status_code == 200
    assert exact_name.json()["read_result"]["kind"] == "TABLE"
    assert exact_name.json()["read_result"]["rows"][0][0] == "EMP-RAMZI-01"

    install_lookup_model(monkeypatch, "EMPLOYEE_PROFILE", name="Ramzi")
    response = post_chat(app, "Donne-moi les informations de Ramzi.")
    assert response.status_code == 200
    result = response.json()["read_result"]
    assert result["kind"] == "AMBIGUOUS"
    assert result["total"] == 2
    assert all(len(row) == 4 for row in result["rows"])
    assert all("@" not in str(cell) for row in result["rows"] for cell in row)
    async with factory() as session:
        audits = list((await session.scalars(select(AuditLog))).all())
    assert len(audits) == 3


@pytest.mark.asyncio
async def test_assistant_reads_workflows_and_only_supported_account_resources(
    assistant_app, monkeypatch
):
    app, _factory, ramzi = assistant_app
    install_lookup_model(monkeypatch, "EMPLOYEE_WORKFLOWS", employee_number=ramzi.employee_number)
    workflows = post_chat(app, "Quels sont les workflows de Ramzi ?")
    assert workflows.status_code == 200
    assert workflows.json()["read_result"]["rows"][0][0] == "ONBOARDING"

    install_lookup_model(monkeypatch, "EMPLOYEE_RESOURCES", employee_number=ramzi.employee_number)
    resources = post_chat(app, "Quels comptes sont associes a Ramzi ?")
    assert resources.status_code == 200
    providers = {row[0] for row in resources.json()["read_result"]["rows"]}
    assert providers == {"github", "google_workspace", "slack"}


@pytest.mark.asyncio
async def test_assistant_lists_active_employees_only(assistant_app, monkeypatch):
    app, _factory, _ramzi = assistant_app
    install_lookup_model(monkeypatch, "ACTIVE_EMPLOYEES")

    response = post_chat(app, "Donne-moi la liste de tous les employes actifs.")

    assert response.status_code == 200, response.text
    result = response.json()["read_result"]
    assert result["title"] == "Employes actifs"
    assert result["total"] == 2
    assert len(result["rows"]) == 2
    assert all(row[-1] == "ACTIVE" for row in result["rows"])


@pytest.mark.asyncio
async def test_assistant_supports_aggregates_departments_and_pending_approvals(
    assistant_app, monkeypatch
):
    app, _factory, _ramzi = assistant_app
    install_lookup_model(monkeypatch, "ACTIVE_EMPLOYEE_COUNT")
    active = post_chat(app, "Combien d'employes sont actifs ?")
    assert active.status_code == 200
    assert active.json()["read_result"]["rows"] == [[2]]

    install_lookup_model(monkeypatch, "EMPLOYEES_BY_DEPARTMENT", department="IT")
    department = post_chat(app, "Quels employes appartiennent au departement IT ?")
    assert department.status_code == 200
    assert department.json()["read_result"]["total"] == 2

    install_lookup_model(monkeypatch, "PENDING_APPROVALS")
    approvals = post_chat(app, "Quelles approbations sont en attente ?")
    assert approvals.status_code == 200
    assert approvals.json()["read_result"]["total"] == 1

    install_lookup_model(monkeypatch, "EMPLOYEE_APPROVALS", employee_number="EMP-RAMZI-01")
    employee_approvals = post_chat(app, "Quelles approbations concernent Ramzi ?")
    assert employee_approvals.status_code == 200
    assert employee_approvals.json()["read_result"]["total"] == 1


@pytest.mark.asyncio
async def test_hr_can_read_employee_audit_history(assistant_app, monkeypatch):
    app, factory, ramzi = assistant_app
    async with factory() as session, session.begin():
        workflow = await session.scalar(select(Workflow).where(Workflow.employee_id == ramzi.id))
        assert workflow is not None
        session.add(AuditLog(
            id=uuid4(), workflow_id=workflow.id, employee_id=ramzi.id,
            event_type="ONBOARDING", actor="system", action="WORKFLOW_CREATED",
            details={}, timestamp=datetime.now(UTC), execution_status="NEEDS_APPROVAL",
        ))

    install_lookup_model(monkeypatch, "EMPLOYEE_AUDIT", employee_number=ramzi.employee_number)
    response = post_chat(app, "Quel est l'historique d'audit de Ramzi ?")
    assert response.status_code == 200
    assert response.json()["read_result"]["rows"][0][1] == "WORKFLOW_CREATED"


@pytest.mark.asyncio
async def test_lookup_preserves_complete_workflow_draft_without_creating_a_workflow(
    assistant_app, monkeypatch
):
    app, factory, ramzi = assistant_app
    install_lookup_model(monkeypatch, "EMPLOYEE_PROFILE", employee_number=ramzi.employee_number)
    draft = {
        "workflow_intent": True,
        "employee_id": "EMP-DRAFT-01",
        "email": "draft.employee@example.invalid",
        "full_name": "Draft Employee",
        "event_type": "ONBOARDING",
        "effective_at": "2026-12-01T09:00:00Z",
        "department": "Engineering",
        "job_title": "Developer",
    }
    response = post_chat(
        app,
        "Donne-moi la fiche de Ramzi.",
        draft=draft,
    )
    assert response.status_code == 200
    body = response.json()
    assert {key: body["draft"][key] for key in draft} == draft
    assert body["ready_for_confirmation"] is True
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(Workflow)) == 1


@pytest.mark.asyncio
async def test_chat_requires_identity_and_audit_tool_checks_role_before_database_read(
    assistant_app, monkeypatch
):
    app, factory, ramzi = assistant_app
    app.dependency_overrides.pop(auth.current_principal, None)
    missing_identity = post_chat(app, "Donne-moi les informations de Ramzi.")
    assert missing_identity.status_code == 401

    install_lookup_model(monkeypatch, "EMPLOYEE_AUDIT", employee_number=ramzi.employee_number)
    forbidden = post_chat(
        app,
        "Consulte l'historique d'audit de Ramzi.",
        headers={"X-WAO-User": "it.reader", "X-WAO-Roles": "IT"},
    )
    assert forbidden.status_code == 403
    install_lookup_model(monkeypatch, "EMPLOYEE_PROFILE", employee_number=ramzi.employee_number)
    forbidden_profile = post_chat(
        app,
        "Donne-moi la fiche de Ramzi.",
        headers={"X-WAO-User": "security.reader", "X-WAO-Roles": "SECURITY"},
    )
    assert forbidden_profile.status_code == 403
    with TestClient(app) as client:
        forbidden_workflow = client.post(
            "/workflows",
            headers={"X-WAO-User": "security.reader", "X-WAO-Roles": "SECURITY"},
            json={
                "employee_id": "EMP-NEW-01",
                "email": "new.employee@example.invalid",
                "full_name": "New Employee",
                "event_type": "ONBOARDING",
                "effective_at": "2026-12-01T09:00:00Z",
                "department": "IT",
                "job_title": "Engineer",
            },
        )
    assert forbidden_workflow.status_code == 403
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 0


@pytest.mark.asyncio
async def test_react_performs_multiple_authorized_reads_for_one_question(
    assistant_app, monkeypatch
):
    app, factory, ramzi = assistant_app
    extraction = {
        "intent": "LOOKUP",
        "reply": "Je consulte la fiche.",
        "lookup": {
            "tool": "EMPLOYEE_PROFILE",
            "employee_number": ramzi.employee_number,
        },
    }
    next_action = {
        "decision": "LOOKUP",
        "lookup": {
            "tool": "EMPLOYEE_WORKFLOWS",
            "employee_number": ramzi.employee_number,
        },
    }

    def respond(prompt):
        rendered = prompt.to_string()
        if "Nouveau message utilisateur" in rendered:
            return AIMessage(content=json.dumps(extraction))
        if "Consultations deja executees" in rendered:
            return AIMessage(content=json.dumps(next_action))
        return AIMessage(content="Voici la fiche et les workflows autorises.")

    monkeypatch.setattr(chatbot, "get_chat_model", lambda: RunnableLambda(respond))
    response = post_chat(
        app,
        f"Donne-moi la fiche et les workflows de {ramzi.employee_number}.",
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["read_results"]) == 2
    assert body["read_result"]["title"].startswith("Workflows de")
    assert body["read_results"][0]["title"].startswith("Fiche de")
    async with factory() as session:
        audits = list((await session.scalars(select(AuditLog))).all())
    assert len(audits) == 2


@pytest.mark.asyncio
async def test_chat_uses_recent_history_for_followup_lookup(assistant_app, monkeypatch):
    app, _factory, ramzi = assistant_app
    extraction = {
        "intent": "LOOKUP",
        "reply": "Je consulte ses workflows.",
        "lookup": {
            "tool": "EMPLOYEE_WORKFLOWS",
            "employee_number": ramzi.employee_number,
        },
    }

    def respond(prompt):
        rendered = prompt.to_string()
        if "Nouveau message utilisateur" in rendered:
            assert ramzi.employee_number in rendered
            return AIMessage(content=json.dumps(extraction))
        return AIMessage(content="Voici les workflows trouves.")

    monkeypatch.setattr(chatbot, "get_chat_model", lambda: RunnableLambda(respond))
    response = post_chat(
        app,
        "Et ses workflows ?",
        history=[{"role": "user", "content": f"Donne-moi la fiche de {ramzi.employee_number}."}],
    )

    assert response.status_code == 200, response.text
    assert response.json()["read_result"]["title"].startswith("Workflows de")


@pytest.mark.asyncio
async def test_user_can_save_list_and_clear_explicit_long_term_memory(assistant_app):
    app, factory, _ramzi = assistant_app
    saved = post_chat(app, "Retiens que je préfère des réponses courtes.")
    assert saved.status_code == 200
    assert "Je retiens" in saved.json()["reply"]

    listed = post_chat(app, "Qu'as-tu mémorisé ?")
    assert listed.status_code == 200
    assert "réponses courtes" in listed.json()["reply"]
    async with factory() as session:
        memories = list((await session.scalars(select(AssistantMemory))).all())
    assert len(memories) == 1
    assert memories[0].user_id == "hr.reader"

    forgotten = post_chat(app, "Oublie toutes mes mémoires.")
    assert forgotten.status_code == 200
    assert "effacé 1" in forgotten.json()["reply"]
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(AssistantMemory)) == 0


@pytest.mark.asyncio
async def test_long_term_memory_rejects_employee_identifiers(assistant_app):
    app, factory, _ramzi = assistant_app
    response = post_chat(
        app,
        "Retiens que l'email de Ramzi est ramzi@example.invalid.",
    )

    assert response.status_code == 200
    assert "ne stocke pas de données personnelles RH" in response.json()["reply"]
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(AssistantMemory)) == 0


def test_langsmith_payload_masking_cannot_be_disabled(monkeypatch):
    for name in (
        "LANGSMITH_TRACING",
        "LANGSMITH_API_KEY",
        "LANGSMITH_PROJECT",
        "LANGSMITH_ENDPOINT",
    ):
        monkeypatch.setenv(name, "")
    monkeypatch.delenv("LANGSMITH_WORKSPACE_ID", raising=False)
    monkeypatch.setenv("LANGSMITH_HIDE_INPUTS", "false")
    monkeypatch.setenv("LANGSMITH_HIDE_OUTPUTS", "false")
    config = type("TraceConfig", (), {
        "langsmith_tracing": True,
        "langsmith_api_key": "test-key",
        "langsmith_project": "WAO-Test",
        "langsmith_endpoint": "https://api.smith.langchain.com",
        "langsmith_workspace_id": None,
    })()
    assert configure_langsmith_tracing(config) is True
    assert os.environ["LANGSMITH_HIDE_INPUTS"] == "true"
    assert os.environ["LANGSMITH_HIDE_OUTPUTS"] == "true"
