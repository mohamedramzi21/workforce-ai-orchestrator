import socket
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.routes import router as workflow_router
from app.api.saas import router as saas_router
from app.api.shadow_it import router as shadow_router
from app.connectors.discovery import SimulatedDiscoveryConnector
from app.core import auth
from app.core.config import settings
from app.db import repository
from app.db.models import (
    Application,
    Base,
    Employee,
    LicenseAssignment,
    ShadowAuditLog,
    SpendRecord,
    Subscription,
)
from app.saas import service as saas_service
from app.shadow_it import service as shadow_service


@pytest.fixture
async def module_db(tmp_path, monkeypatch):
    db_path = tmp_path / "modules.sqlite"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    now = datetime.now(UTC)
    employee = Employee(
        id=uuid4(), employee_number="EMP-MODULE-01", first_name="Demo", last_name="User",
        email="module-user@example.invalid", department="Engineering", position="Engineer",
        employment_status="ACTIVE",
    )
    apps = [
        Application(id=uuid4(), name="GitHub", provider="github", sanction_status="SANCTIONED"),
        Application(id=uuid4(), name="Google Workspace", provider="google_workspace", sanction_status="SANCTIONED"),
        Application(id=uuid4(), name="Slack", provider="slack", sanction_status="SANCTIONED"),
        Application(id=uuid4(), name="Notion", provider="notion", category="COLLABORATION"),
    ]
    async with factory() as session, session.begin():
        session.add_all([employee, *apps])
        await session.flush()
        notion = next(app for app in apps if app.provider == "notion")
        session.add_all([
            Subscription(
                id=uuid4(), application_id=notion.id, plan="Team", cost_per_seat=Decimal("25.00"),
                currency="USD", billing_cycle="ANNUAL", renewal_date=date.today() + timedelta(days=30),
                seats_purchased=10, notice_days=30,
            ),
            LicenseAssignment(
                id=uuid4(), application_id=notion.id, employee_id=employee.id,
                last_activity_at=now - timedelta(days=100), status="ACTIVE",
            ),
            SpendRecord(
                id=uuid4(), application_id=notion.id, amount=Decimal("250.00"), currency="USD",
                recorded_on=date.today(), source="fixture-csv", department="Engineering",
            ),
        ])
    modules = [
        repository, saas_service, shadow_service,
    ]
    for module in modules:
        monkeypatch.setattr(module, "SessionLocal", factory)
    monkeypatch.setattr("app.api.routes.SessionLocal", factory)
    monkeypatch.setattr("app.api.saas.SessionLocal", factory)
    monkeypatch.setattr(settings, "execution_mode", "simulation")
    monkeypatch.setattr(settings, "enable_shadow_it_agent", False)
    monkeypatch.setattr(settings, "enable_llm_advisor", False)

    app = FastAPI()
    app.include_router(workflow_router)
    app.include_router(saas_router)
    app.include_router(shadow_router)
    app.dependency_overrides[auth.current_principal] = lambda: auth.Principal(
        user_id="test.operator", roles=frozenset({"IT", "SECURITY", "FINANCE", "HR"})
    )
    yield app, factory, employee
    await engine.dispose()


def client_for(app):
    return TestClient(app)


def test_saas_and_shadow_routes_require_development_role_headers(monkeypatch):
    monkeypatch.setattr(settings, "environment", "development")
    app = FastAPI()
    app.include_router(saas_router)
    app.include_router(shadow_router)
    with client_for(app) as client:
        missing_identity = client.get("/saas/applications")
        wrong_role = client.get(
            "/shadow-it/findings",
            headers={"X-WAO-User": "demo.reader", "X-WAO-Roles": "USER"},
        )
    assert missing_identity.status_code == 401
    assert wrong_role.status_code == 403


@pytest.mark.asyncio
async def test_unused_license_and_renewal_rules():
    from app.saas.rules import is_license_unused, potential_savings, renewal_is_due_soon

    now = datetime(2026, 11, 23, tzinfo=UTC)
    assert is_license_unused(now - timedelta(days=91), 90, now=now)
    assert not is_license_unused(now - timedelta(days=90), 90, now=now)
    assert is_license_unused(None, 90, now=now)
    assert potential_savings(Decimal("12.50"), 3) == Decimal("37.50")
    assert renewal_is_due_soon(date(2026, 12, 23), 30, 30, today=date(2026, 11, 23))
    assert not renewal_is_due_soon(date(2027, 6, 1), 30, 30, today=date(2026, 11, 23))


@pytest.mark.asyncio
async def test_risk_score_is_deterministic_and_counts_ai_and_sensitive_scopes():
    from app.saas.rules import risk_score

    score = risk_score(4, ["email.read", "drive.read"], is_declared=False, is_ai_tool=True)
    assert score == 84
    assert score == risk_score(4, ["email.read", "drive.read"], is_declared=False, is_ai_tool=True)
    assert risk_score(2, [], is_declared=True, is_ai_tool=False) == 2


@pytest.mark.asyncio
async def test_simulated_discovery_does_not_open_network(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("simulation attempted network access")

    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)
    observations = await SimulatedDiscoveryConnector().scan_sources()
    assert len(observations) >= 6
    assert sum(item["is_ai_tool"] for item in observations) >= 1
    assert len({item["provider_key"] for item in observations if item["is_ai_tool"] is False}) >= 3


@pytest.mark.asyncio
async def test_saas_routes_report_renewals_unused_licenses_and_spend(module_db):
    app, _factory, _employee = module_db
    with client_for(app) as client:
        renewals = client.get("/saas/renewals?within_days=30")
        unused = client.get("/saas/licenses/unused?inactive_days=90")
        spend = client.get("/saas/spend/summary")
    assert renewals.status_code == 200, renewals.text
    assert len(renewals.json()) == 1
    assert unused.status_code == 200
    assert unused.json()[0]["potential_savings"] == "25.00"
    assert spend.status_code == 200
    assert spend.json()["by_application"][0]["application"] == "Notion"
    assert spend.json()["by_department"][0]["department"] == "Engineering"


@pytest.mark.asyncio
async def test_shadow_scan_fixtures_audit_and_accept_decision(module_db):
    app, factory, _employee = module_db
    with client_for(app) as client:
        scan = client.post("/shadow-it/scans")
        assert scan.status_code == 201
        body = scan.json()
        assert len(body["findings"]) >= 6
        assert len(body["scans"]) == 3
        assert sum(item["status"] == "ACCEPTED" for item in body["findings"]) >= 3
        assert any(item["is_ai_tool"] for item in body["findings"])
        notion = next(item for item in body["findings"] if item["provider_key"] == "notion")
        decision = client.post(
            f"/shadow-it/findings/{notion['id']}/decision", json={"decision": "ACCEPT"}
        )
        filtered = client.get("/shadow-it/findings?status=ACCEPTED&ai_tool=false")
    assert decision.status_code == 200
    assert decision.json()["status"] == "ACCEPTED"
    assert filtered.status_code == 200
    assert any(item["provider_key"] == "notion" for item in filtered.json())

    async with factory() as session:
        audits = await session.scalar(select(func.count()).select_from(ShadowAuditLog))
        notion = await session.scalar(select(Application).where(Application.provider == "notion"))
        sanction_status = notion.sanction_status
    assert audits >= len(body["findings"]) + 1
    assert sanction_status == "SANCTIONED"


@pytest.mark.asyncio
async def test_client_approval_flag_does_not_approve_offboarding_with_license(module_db):
    app, _factory, employee = module_db
    with client_for(app) as client:
        response = client.post("/workflows", json={
            "employee_id": employee.employee_number,
            "email": employee.email,
            "full_name": "Demo User",
            "event_type": "OFFBOARDING",
            "effective_at": "2026-12-01T09:00:00Z",
            "department": employee.department,
            "job_title": employee.position,
            "approval_granted": True,
            "approver_id": "attacker-controlled",
        })
        body = response.json()
        decisions = []
        for approval in body.get("approvals", []):
            decisions.append(client.post(
                f"/approvals/{approval['id']}/decision", json={"decision": "APPROVE"}
            ))
    assert response.status_code == 200
    assert body["status"] == "NEEDS_APPROVAL"
    assert body["execution_results"] == []
    assert any(action["action"] == "RECLAIM_LICENSE" for action in body["proposed_actions"])
    assert body["approvals"] and all(item["decision"] == "PENDING" for item in body["approvals"])
    assert all(item.status_code == 200 for item in decisions)
    if decisions:
        assert decisions[-1].json()["workflow_status"] == "SIMULATION_VERIFIED"
