from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from app.db.models import Approval, AuditLog, Employee, Resource, Workflow
from app.db.session import SessionLocal
from app.schemas import ChatbotLookupCommand, ChatbotReadResult

_SUPPORTED_PROVIDERS = ("github", "google_workspace", "slack")
_EMPLOYEE_TOOLS = {
    "EMPLOYEE_PROFILE",
    "EMPLOYEE_WORKFLOWS",
    "EMPLOYEE_RESOURCES",
    "EMPLOYEE_APPROVALS",
    "EMPLOYEE_AUDIT",
}


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _employee_name(employee: Employee) -> str:
    return f"{employee.first_name} {employee.last_name}".strip()


async def list_employees(*, limit: int, offset: int) -> list[Employee]:
    """Shared paginated read used by GET /employees."""
    async with SessionLocal() as session:
        result = await session.scalars(
            select(Employee)
            .options(selectinload(Employee.manager))
            .order_by(Employee.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.all())


async def _find_employee_candidates(
    session,
    command: ChatbotLookupCommand,
) -> list[Employee]:
    locators = [
        ("employee_number", command.employee_number),
        ("email", command.email),
        ("name", command.name),
    ]
    supplied = [(key, value.strip()) for key, value in locators if value and value.strip()]
    if len(supplied) != 1:
        raise ValueError("Specify exactly one employee number, email, or name.")

    locator, value = supplied[0]
    statement = select(Employee).options(selectinload(Employee.manager))
    if locator == "employee_number":
        statement = statement.where(Employee.employee_number == value)
    elif locator == "email":
        statement = statement.where(func.lower(Employee.email) == value.casefold())
    else:
        tokens = [token for token in value.split() if token]
        if not tokens:
            return []
        escaped_tokens = [token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for token in tokens]
        conditions = [
            or_(
                Employee.first_name.ilike(f"%{token}%", escape="\\"),
                Employee.last_name.ilike(f"%{token}%", escape="\\"),
            )
            for token in escaped_tokens
        ]
        statement = statement.where(and_(*conditions))

    rows = await session.scalars(
        statement.order_by(Employee.last_name, Employee.first_name, Employee.employee_number).limit(6)
    )
    return list(rows.all())


def _add_access_audits(
    session,
    *,
    actor: str,
    tool: str,
    employee_ids: list[UUID],
    result_count: int,
) -> None:
    targets: list[UUID | None] = list(dict.fromkeys(employee_ids)) or [None]
    for employee_id in targets:
        session.add(
            AuditLog(
                id=uuid4(),
                workflow_id=None,
                employee_id=employee_id,
                event_type="DATA_ACCESS",
                actor=actor[:128],
                action=f"ASSISTANT_READ_{tool}",
                details={"channel": "assistant", "result_count": result_count},
                timestamp=datetime.now(UTC),
                execution_status="READ",
            )
        )


async def run_assistant_lookup(
    command: ChatbotLookupCommand,
    *,
    actor: str,
) -> ChatbotReadResult:
    """Execute one allowlisted SQLAlchemy read and append a minimal access audit."""
    tool = command.tool
    async with SessionLocal() as session, session.begin():
        target_employee: Employee | None = None
        employee_ids: list[UUID] = []
        rows: list[list[str | int | None]]

        if tool == "ACTIVE_EMPLOYEES":
            employees_result = await session.scalars(
                select(Employee)
                .where(Employee.employment_status == "ACTIVE")
                .order_by(Employee.last_name, Employee.first_name, Employee.employee_number)
                .limit(200)
            )
            employees = list(employees_result.all())
            employee_ids = [employee.id for employee in employees]
            active_count = await session.scalar(
                select(func.count())
                .select_from(Employee)
                .where(Employee.employment_status == "ACTIVE")
            )
            rows = [
                [
                    employee.employee_number,
                    _employee_name(employee),
                    employee.email,
                    employee.department,
                    employee.position,
                    employee.employment_status,
                ]
                for employee in employees
            ]
            result = ChatbotReadResult(
                kind="TABLE",
                title="Employes actifs",
                columns=["Matricule", "Nom", "E-mail", "Departement", "Poste", "Statut"],
                rows=rows,
                total=int(active_count or 0),
            )

        elif tool == "ACTIVE_EMPLOYEE_COUNT":
            count = await session.scalar(
                select(func.count()).select_from(Employee).where(
                    Employee.employment_status == "ACTIVE"
                )
            )
            result = ChatbotReadResult(
                kind="SUMMARY",
                title="Employes actifs",
                columns=["Nombre"],
                rows=[[int(count or 0)]],
                total=int(count or 0),
            )

        elif tool == "EMPLOYEES_BY_DEPARTMENT":
            department = (command.department or "").strip()
            if not department:
                raise ValueError("A department is required for this lookup.")
            employees_result = await session.scalars(
                select(Employee)
                .where(func.lower(Employee.department) == department.casefold())
                .order_by(Employee.last_name, Employee.first_name)
                .limit(50)
            )
            employees = list(employees_result.all())
            employee_ids = [employee.id for employee in employees]
            rows = [
                [
                    employee.employee_number,
                    _employee_name(employee),
                    employee.position,
                    employee.employment_status,
                ]
                for employee in employees
            ]
            result = ChatbotReadResult(
                kind="TABLE",
                title=f"Employes du departement {department}",
                columns=["Matricule", "Nom", "Poste", "Statut"],
                rows=rows,
                total=len(rows),
            )

        elif tool == "PENDING_APPROVALS":
            rows_result = await session.execute(
                select(Approval, Workflow, Employee)
                .join(Workflow, Approval.workflow_id == Workflow.id)
                .join(Employee, Workflow.employee_id == Employee.id)
                .where(Approval.decision == "PENDING")
                .order_by(Approval.created_at.desc())
                .limit(50)
            )
            pending = list(rows_result.all())
            employee_ids = [employee.id for _approval, _workflow, employee in pending]
            rows = [
                [
                    employee.employee_number,
                    _employee_name(employee),
                    workflow.event_type,
                    approval.decision,
                    _iso(approval.created_at),
                ]
                for approval, workflow, employee in pending
            ]
            result = ChatbotReadResult(
                kind="TABLE",
                title="Approbations en attente",
                columns=["Matricule", "Employe", "Evenement", "Decision", "Creee le"],
                rows=rows,
                total=len(rows),
            )

        elif tool in _EMPLOYEE_TOOLS:
            candidates = await _find_employee_candidates(session, command)
            if not candidates:
                result = ChatbotReadResult(
                    kind="NOT_FOUND",
                    title="Aucun employe trouve",
                    total=0,
                )
            elif len(candidates) > 1:
                employee_ids = [employee.id for employee in candidates]
                rows = [
                    [
                        employee.employee_number,
                        _employee_name(employee),
                        employee.department,
                        employee.employment_status,
                    ]
                    for employee in candidates
                ]
                result = ChatbotReadResult(
                    kind="AMBIGUOUS",
                    title="Plusieurs employes correspondent",
                    columns=["Matricule", "Nom", "Departement", "Statut"],
                    rows=rows,
                    total=len(rows),
                )
            else:
                target_employee = candidates[0]
                employee_ids = [target_employee.id]
                if tool == "EMPLOYEE_PROFILE":
                    result = ChatbotReadResult(
                        kind="TABLE",
                        title=f"Fiche de {_employee_name(target_employee)}",
                        columns=[
                            "Matricule", "Nom", "E-mail", "Departement", "Poste",
                            "Statut", "Date d'arrivee", "Date de depart", "Manager",
                        ],
                        rows=[[
                            target_employee.employee_number,
                            _employee_name(target_employee),
                            target_employee.email,
                            target_employee.department,
                            target_employee.position,
                            target_employee.employment_status,
                            _iso(target_employee.hire_date),
                            _iso(target_employee.termination_date),
                            _employee_name(target_employee.manager) if target_employee.manager else None,
                        ]],
                        total=1,
                    )
                elif tool == "EMPLOYEE_WORKFLOWS":
                    workflows_result = await session.scalars(
                        select(Workflow)
                        .where(Workflow.employee_id == target_employee.id)
                        .order_by(Workflow.created_at.desc())
                        .limit(50)
                    )
                    workflows = list(workflows_result.all())
                    rows = [[
                        workflow.event_type,
                        workflow.status,
                        workflow.risk_level,
                        workflow.execution_mode,
                        _iso(workflow.created_at),
                        _iso(workflow.completed_at),
                    ] for workflow in workflows]
                    result = ChatbotReadResult(
                        kind="TABLE",
                        title=f"Workflows de {_employee_name(target_employee)}",
                        columns=["Evenement", "Statut", "Risque", "Mode", "Cree le", "Termine le"],
                        rows=rows,
                        total=len(rows),
                    )
                elif tool == "EMPLOYEE_RESOURCES":
                    resources_result = await session.scalars(
                        select(Resource)
                        .where(
                            Resource.employee_id == target_employee.id,
                            Resource.provider.in_(_SUPPORTED_PROVIDERS),
                        )
                        .order_by(Resource.provider, Resource.external_id)
                        .limit(100)
                    )
                    resources = list(resources_result.all())
                    rows = [[
                        resource.provider,
                        resource.external_id,
                        resource.resource_type,
                        resource.access_level,
                        resource.status,
                        _iso(resource.discovered_at),
                    ] for resource in resources]
                    result = ChatbotReadResult(
                        kind="TABLE",
                        title=f"Comptes associes a {_employee_name(target_employee)}",
                        columns=["Fournisseur", "Compte", "Type", "Acces", "Statut", "Decouvert le"],
                        rows=rows,
                        total=len(rows),
                    )
                elif tool == "EMPLOYEE_APPROVALS":
                    approvals_result = await session.execute(
                        select(Approval, Workflow)
                        .join(Workflow, Approval.workflow_id == Workflow.id)
                        .where(Workflow.employee_id == target_employee.id)
                        .order_by(Approval.created_at.desc())
                        .limit(50)
                    )
                    approvals = list(approvals_result.all())
                    rows = [[
                        workflow.event_type,
                        approval.decision,
                        _iso(approval.created_at),
                        _iso(approval.decided_at),
                    ] for approval, workflow in approvals]
                    result = ChatbotReadResult(
                        kind="TABLE",
                        title=f"Approbations de {_employee_name(target_employee)}",
                        columns=["Evenement", "Decision", "Creee le", "Traitee le"],
                        rows=rows,
                        total=len(rows),
                    )
                else:
                    audits_result = await session.scalars(
                        select(AuditLog)
                        .where(AuditLog.employee_id == target_employee.id)
                        .order_by(AuditLog.timestamp.desc())
                        .limit(50)
                    )
                    audits = list(audits_result.all())
                    rows = [[
                        audit.event_type,
                        audit.action,
                        audit.actor,
                        audit.execution_status,
                        _iso(audit.timestamp),
                    ] for audit in audits]
                    result = ChatbotReadResult(
                        kind="TABLE",
                        title=f"Historique d'audit de {_employee_name(target_employee)}",
                        columns=["Evenement", "Action", "Acteur", "Statut", "Date"],
                        rows=rows,
                        total=len(rows),
                    )
        else:
            raise ValueError("Unsupported assistant lookup tool.")

        _add_access_audits(
            session,
            actor=actor,
            tool=tool,
            employee_ids=employee_ids,
            result_count=result.total,
        )
        return result
