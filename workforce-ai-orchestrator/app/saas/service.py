from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.models import (
    Application,
    Employee,
    LicenseAssignment,
    SpendRecord,
    Subscription,
)
from app.db.session import SessionLocal
from app.saas.rules import (
    is_license_unused,
    potential_savings,
    renewal_is_due_soon,
    renewal_notice_date,
    spend_summary,
)


async def active_license_resources(employee_number: str) -> list[dict[str, Any]]:
    """Return non-identifying license resources for inclusion in an offboarding graph state."""
    async with SessionLocal() as session:
        rows = await session.execute(
            select(LicenseAssignment, Application)
            .join(Application, Application.id == LicenseAssignment.application_id)
            .join(Employee, Employee.id == LicenseAssignment.employee_id)
            .where(
                Employee.employee_number == employee_number,
                LicenseAssignment.status == "ACTIVE",
            )
        )
        return [
            {
                "provider": application.provider,
                "external_id": f"license:{assignment.id}",
                "resource_type": "SAAS_LICENSE",
                "access_level": "LICENSED",
                "ownership_type": "EMPLOYEE",
                "status": assignment.status,
                "metadata": {
                    "license_assignment_id": str(assignment.id),
                    "application_id": str(application.id),
                    "application_name": application.name,
                },
            }
            for assignment, application in rows.all()
        ]


async def list_renewals(within_days: int, *, today: date | None = None) -> list[dict[str, Any]]:
    current_day = today or datetime.now(UTC).date()
    async with SessionLocal() as session:
        rows = await session.execute(
            select(Subscription, Application)
            .join(Application, Application.id == Subscription.application_id)
            .where(Subscription.status == "ACTIVE")
            .order_by(Subscription.renewal_date)
        )
    results = []
    for subscription, application in rows.all():
        if not renewal_is_due_soon(
            subscription.renewal_date,
            subscription.notice_days,
            within_days,
            today=current_day,
        ):
            continue
        notice_date = renewal_notice_date(subscription.renewal_date, subscription.notice_days)
        results.append(
            {
                "subscription_id": subscription.id,
                "application_id": application.id,
                "application_name": application.name,
                "plan": subscription.plan,
                "cost_per_seat": subscription.cost_per_seat,
                "currency": subscription.currency,
                "renewal_date": subscription.renewal_date,
                "notice_date": notice_date,
                "notice_days": subscription.notice_days,
                "seats_purchased": subscription.seats_purchased,
                "days_until_notice": (notice_date - current_day).days,
            }
        )
    return results


async def list_unused_licenses(inactive_days: int, *, now: datetime | None = None) -> list[dict[str, Any]]:
    current = now or datetime.now(UTC)
    async with SessionLocal() as session:
        rows = await session.execute(
            select(LicenseAssignment, Application, Employee)
            .join(Application, Application.id == LicenseAssignment.application_id)
            .join(Employee, Employee.id == LicenseAssignment.employee_id)
            .where(LicenseAssignment.status == "ACTIVE")
            .order_by(Application.name, Employee.employee_number)
        )
        subscriptions = await session.execute(
            select(Subscription)
            .where(Subscription.status == "ACTIVE")
            .order_by(Subscription.renewal_date.desc())
        )
    per_seat: dict[UUID, tuple[Any, str]] = {}
    for subscription in subscriptions.scalars():
        per_seat.setdefault(
            subscription.application_id,
            (subscription.cost_per_seat, subscription.currency),
        )
    results = []
    for assignment, application, employee in rows.all():
        if not is_license_unused(assignment.last_activity_at, inactive_days, now=current):
            continue
        cost, currency = per_seat.get(assignment.application_id, (Decimal("0.00"), "USD"))
        activity_days = (
            (current - (assignment.last_activity_at.replace(tzinfo=UTC) if assignment.last_activity_at.tzinfo is None else assignment.last_activity_at.astimezone(UTC))).days
            if assignment.last_activity_at is not None
            else None
        )
        results.append(
            {
                "assignment_id": assignment.id,
                "application_id": application.id,
                "application_name": application.name,
                "employee_number": employee.employee_number,
                "department": employee.department,
                "employee_email": employee.email,
                "employee_name": f"{employee.first_name} {employee.last_name}".strip(),
                "employee_position": employee.position,
                "provider_key": application.provider,
                "last_activity_at": assignment.last_activity_at,
                "inactive_days": activity_days,
                "cost_per_seat": cost,
                "currency": currency,
                "potential_savings": potential_savings(cost, 1),
            }
        )
    return results


async def get_spend_summary() -> dict[str, list[dict[str, Any]]]:
    async with SessionLocal() as session:
        rows = await session.execute(
            select(SpendRecord, Application.name)
            .join(Application, Application.id == SpendRecord.application_id)
        )
    records = [
        {
            "application": application_name,
            "amount": record.amount,
            "currency": record.currency,
            "department": record.department,
        }
        for record, application_name in rows.all()
    ]
    return spend_summary(records)


async def application_detail(application_id: UUID) -> Application | None:
    async with SessionLocal() as session:
        return await session.scalar(
            select(Application)
            .where(Application.id == application_id)
            .options(
                selectinload(Application.subscriptions),
                selectinload(Application.license_assignments).selectinload(
                    LicenseAssignment.employee
                ),
                selectinload(Application.spend_records),
            )
        )


def ensure_simulation_mode() -> None:
    if settings.execution_mode.casefold() != "simulation":
        raise RuntimeError("SaaS and Shadow IT connectors are simulation-only in this release.")
