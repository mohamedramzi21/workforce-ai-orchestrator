"""Import the legacy SQLite database into an Alembic-migrated PostgreSQL database."""

import argparse
import asyncio
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select

from app.core.config import settings
from app.db.models import (
    AIAnalysis,
    Application,
    Approval,
    AuditLog,
    Employee,
    Resource,
    Workflow,
    WorkflowAction,
)
from app.db.session import SessionLocal, engine

PROVIDERS = {
    "github": "GitHub",
    "google_workspace": "Google Workspace",
    "slack": "Slack",
}


def parse_json(value, default):
    if isinstance(value, (dict, list)):
        return value
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def as_datetime(value, default=None):
    if not value:
        return default
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return default


def stable_uuid(value: str, namespace: str) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return uuid5(NAMESPACE_URL, f"wao:{namespace}:{value}")


def split_name(value: str) -> tuple[str, str]:
    parts = (value or "Unknown Employee").strip().split(maxsplit=1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def redact_legacy_advisory(advisory: str, employee: dict, resources: list[dict]) -> str:
    values = [
        employee.get("id"),
        employee.get("employee_number"),
        employee.get("email"),
        employee.get("full_name"),
        *(row.get("external_id") for row in resources),
    ]
    redacted = advisory
    for value in values:
        if value:
            redacted = redacted.replace(str(value), "[REDACTED]")
    return redacted


def read_legacy_database(path: Path) -> dict[str, list[dict]]:
    if not path.is_file():
        raise FileNotFoundError(f"SQLite source not found: {path}")
    connection = sqlite3.connect(
        f"file:{path.resolve().as_posix()}?mode=ro", uri=True
    )
    connection.row_factory = sqlite3.Row
    try:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }

        def rows(table: str) -> list[dict]:
            if table not in tables:
                return []
            return [dict(row) for row in connection.execute(f'SELECT * FROM "{table}"')]

        return {
            "employees": rows("employees"),
            "workflows": rows("workflows"),
            "resources": rows("employee_resources") or rows("resources"),
            "approvals": rows("approvals"),
            "audits": rows("audit_logs"),
        }
    finally:
        connection.close()


def create_backup(source: Path, backup_dir: Path | None) -> Path:
    folder = backup_dir or (source.parent / "backups")
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    destination = folder / f"{source.name}.pre-postgres-{stamp}.bak"
    src = sqlite3.connect(f"file:{source.resolve().as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return destination


async def import_in_transaction(session, data: dict[str, list[dict]]) -> dict[str, int]:
    employee_ids: dict[str, UUID] = {}
    workflow_ids: dict[str, UUID] = {}
    resource_ids: dict[tuple[str, ...], UUID] = {}
    action_ids: dict[tuple[str, str, str], list[UUID]] = {}
    counts = {
        "employees": 0,
        "workflows": 0,
        "resources": 0,
        "actions": 0,
        "approvals": 0,
        "audit_logs": 0,
        "ai_analyses": 0,
    }
    now = datetime.now(UTC)

    for provider, name in PROVIDERS.items():
        application = await session.scalar(
            select(Application).where(Application.provider == provider)
        )
        if application is None:
            session.add(
                Application(
                    id=uuid5(NAMESPACE_URL, f"wao:application:{provider}"),
                    name=name,
                    provider=provider,
                )
            )

    for old in data["employees"]:
        number = str(old.get("employee_number") or old.get("id") or "")
        if not number:
            continue
        internal_id = uuid5(NAMESPACE_URL, f"wao:employee:{number}")
        employee_ids[number] = internal_id
        first_name, last_name = split_name(old.get("full_name", ""))
        await session.merge(
            Employee(
                id=internal_id,
                employee_number=number,
                first_name=old.get("first_name") or first_name,
                last_name=old.get("last_name") or last_name,
                email=old.get("email") or f"missing-{internal_id}@invalid.local",
                department=old.get("department") or "Unassigned",
                position=old.get("position") or old.get("job_title") or "Unassigned",
                manager_id=None,
                hire_date=old.get("hire_date"),
                termination_date=old.get("termination_date"),
                employment_status=(
                    old.get("employment_status") or old.get("status") or "PENDING"
                ),
                created_at=as_datetime(old.get("created_at"), now),
                updated_at=as_datetime(old.get("updated_at"), now),
            )
        )
        counts["employees"] += 1

    await session.flush()

    workflow_rows: dict[str, dict] = {}
    for old in data["workflows"]:
        old_id = str(old.get("id") or "")
        employee_number = str(old.get("employee_id") or "")
        employee_id = employee_ids.get(employee_number)
        if not old_id or employee_id is None:
            continue
        workflow_id = stable_uuid(old_id, "workflow")
        workflow_ids[old_id] = workflow_id
        workflow_rows[old_id] = old
        state = parse_json(old.get("state_json"), {})
        result = state.get("result", {}) if isinstance(state, dict) else {}
        request_data = state.get("request", {}) if isinstance(state, dict) else {}
        created_at = as_datetime(old.get("created_at"), now)
        await session.merge(
            Workflow(
                id=workflow_id,
                employee_id=employee_id,
                event_type=old.get("workflow_type") or old.get("event_type") or "ONBOARDING",
                status=old.get("status") or "UNKNOWN",
                risk_level=result.get("risk_level", "LOW"),
                risk_findings=result.get("risk_findings", []),
                execution_mode="simulation",
                started_at=created_at,
                completed_at=(
                    None
                    if old.get("status") == "NEEDS_APPROVAL"
                    else as_datetime(old.get("updated_at") or old.get("created_at"), now)
                ),
                state_json={
                    "messages": result.get("messages", [])
                    if isinstance(result, dict)
                    else [],
                    "legacy_import": True,
                    "approval_granted": bool(request_data.get("approval_granted")),
                },
                created_at=created_at,
                updated_at=as_datetime(old.get("updated_at") or old.get("created_at"), now),
            )
        )
        counts["workflows"] += 1

        # The legacy workflow JSON retains the discovery-to-workflow relation.
        for item in result.get("discovered_resources", []) if isinstance(result, dict) else []:
            if not isinstance(item, dict):
                continue
            provider = str(item.get("provider") or "unknown")
            external_id = str(item.get("external_id") or "")
            if not external_id:
                continue
            resource_key = (employee_number, provider, external_id, old_id)
            resource_id = uuid5(
                NAMESPACE_URL, f"wao:workflow-resource:{old_id}:{provider}:{external_id}"
            )
            resource_ids[resource_key] = resource_id
            await session.merge(
                Resource(
                    id=resource_id,
                    employee_id=employee_id,
                    workflow_id=workflow_id,
                    provider=provider,
                    external_id=external_id,
                    resource_type=item.get("resource_type") or "UNKNOWN",
                    access_level=item.get("access_level") or "STANDARD",
                    ownership_type=item.get("ownership_type") or "PERSONAL",
                    status=item.get("status") or "UNKNOWN",
                    discovered_at=created_at,
                    metadata_json=item,
                )
            )
            counts["resources"] += 1

    await session.flush()

    # Legacy resources were deduplicated per employee and had no workflow provenance.
    for old in data["resources"]:
        employee_number = str(old.get("employee_id") or "")
        employee_id = employee_ids.get(employee_number)
        provider = str(old.get("provider") or "unknown")
        external_id = str(old.get("external_id") or "")
        if employee_id is None or not external_id:
            continue
        key = (employee_number, provider, external_id)
        resource_id = uuid5(NAMESPACE_URL, "wao:resource:" + ":".join(key))
        resource_ids[key] = resource_id
        metadata = parse_json(old.get("metadata"), {})
        if not isinstance(metadata, dict):
            metadata = {"legacy_metadata": metadata}
        metadata["legacy_import_note"] = (
            "Source schema did not retain the discovery workflow or original timestamp."
        )
        await session.merge(
            Resource(
                id=resource_id,
                employee_id=employee_id,
                workflow_id=None,
                provider=provider,
                external_id=external_id,
                resource_type=old.get("resource_type") or "UNKNOWN",
                access_level=old.get("access_level") or "STANDARD",
                ownership_type=old.get("ownership_type") or "PERSONAL",
                status=old.get("status") or "UNKNOWN",
                discovered_at=now,
                metadata_json=metadata,
            )
        )
        counts["resources"] += 1

    await session.flush()

    for old_workflow_id, workflow_id in workflow_ids.items():
        old = workflow_rows[old_workflow_id]
        employee_number = str(old.get("employee_id") or "")
        state = parse_json(old.get("state_json"), {})
        result = state.get("result", {}) if isinstance(state, dict) else {}
        proposed = result.get("proposed_actions", []) if isinstance(result, dict) else []
        executions = result.get("execution_results", []) if isinstance(result, dict) else []
        execution_by_resource = {
            (item.get("provider"), item.get("resource_id")): item
            for item in executions
            if isinstance(item, dict)
        }
        for item in proposed:
            if not isinstance(item, dict):
                continue
            provider = str(item.get("provider") or "unknown")
            external_id = str(item.get("resource_id") or "")
            action_type = str(item.get("action") or "UNKNOWN")
            action_resource_id = resource_ids.get((employee_number, provider, external_id, old_workflow_id))
            if action_resource_id is None:
                action_resource_id = resource_ids.get((employee_number, provider, external_id))
            stable_key = (old_workflow_id, action_type, provider + ":" + external_id)
            action_id = uuid5(NAMESPACE_URL, "wao:action:" + ":".join(stable_key))
            action_ids.setdefault((old_workflow_id, action_type, provider), []).append(action_id)
            execution = execution_by_resource.get((provider, external_id), {})
            action_status = (
                "SIMULATED" if execution
                else "PENDING_APPROVAL" if old.get("status") == "NEEDS_APPROVAL"
                else "PROPOSED"
            )
            await session.merge(
                WorkflowAction(
                    id=action_id,
                    workflow_id=workflow_id,
                    resource_id=action_resource_id,
                    action_type=action_type,
                    status=action_status,
                    requires_approval=bool(item.get("requires_approval", False)),
                    execution_result=execution,
                    created_at=as_datetime(old.get("created_at"), now),
                    executed_at=None,
                )
            )
            counts["actions"] += 1

    await session.flush()

    for old in data["approvals"]:
        old_id = str(old.get("id") or "")
        old_workflow_id = str(old.get("workflow_id") or "")
        approval_workflow_id = workflow_ids.get(old_workflow_id)
        if not old_id or approval_workflow_id is None:
            continue
        label = str(old.get("action") or "")
        parts = label.split(":", 1)
        action_type = parts[0] if parts else ""
        provider = parts[1] if len(parts) > 1 else ""
        matches = action_ids.get((old_workflow_id, action_type, provider), [])
        approval_action_id = matches[0] if len(matches) == 1 else None
        old_status = str(old.get("status") or "PENDING").upper()
        decision = (
            "APPROVED" if old_status in ("APPROVED", "SIMULATED")
            else "REJECTED" if old_status == "REJECTED"
            else "PENDING"
        )
        await session.merge(
            Approval(
                id=stable_uuid(old_id, "approval"),
                workflow_id=approval_workflow_id,
                action_id=approval_action_id,
                approver_id=old.get("approver_id"),
                decision=decision,
                comment=(
                    "Legacy SIMULATED approval imported; no external system was changed."
                    if old_status == "SIMULATED"
                    else None
                ),
                decided_at=as_datetime(old.get("decided_at")),
                created_at=as_datetime(old.get("created_at"), now),
            )
        )
        counts["approvals"] += 1

    for old in data["audits"]:
        old_id = str(old.get("id") or "")
        old_workflow_id = str(old.get("workflow_id") or "")
        audit_workflow_id = workflow_ids.get(old_workflow_id)
        workflow_row = workflow_rows.get(old_workflow_id)
        if not old_id or audit_workflow_id is None or workflow_row is None:
            continue
        details = parse_json(old.get("result") or old.get("details"), {})
        if not isinstance(details, dict):
            details = {"legacy_details": details}
        employee_number = str(workflow_row.get("employee_id") or "")
        await session.merge(
            AuditLog(
                id=stable_uuid(old_id, "audit"),
                workflow_id=audit_workflow_id,
                employee_id=employee_ids[employee_number],
                event_type=workflow_row.get("workflow_type")
                or workflow_row.get("event_type")
                or "UNKNOWN",
                actor=old.get("actor") or "legacy_import",
                action=old.get("action") or "LEGACY_AUDIT",
                details=details,
                timestamp=as_datetime(old.get("created_at") or old.get("timestamp"), now),
                execution_status=details.get(
                    "status", workflow_row.get("status", "UNKNOWN")
                ),
            )
        )
        counts["audit_logs"] += 1

    for old_workflow_id, workflow_id in workflow_ids.items():
        old = workflow_rows[old_workflow_id]
        state = parse_json(old.get("state_json"), {})
        result = state.get("result", {}) if isinstance(state, dict) else {}
        advisory = result.get("llm_advisory") if isinstance(result, dict) else None
        if not advisory or str(advisory).startswith("LLM advisor disabled;"):
            continue
        employee_number = str(old.get("employee_id") or "")
        employee = next((
            row for row in data["employees"]
            if str(row.get("id") or row.get("employee_number") or "") == employee_number
        ), {})
        matching_resources = [
            row for row in data["resources"]
            if str(row.get("employee_id") or "") == employee_number
        ]
        advisory = redact_legacy_advisory(str(advisory), employee, matching_resources)
        await session.merge(
            AIAnalysis(
                id=uuid5(NAMESPACE_URL, f"wao:ai-analysis:{old_workflow_id}:deepseek"),
                workflow_id=audit_workflow_id,
                provider=settings.llm_provider,
                model=settings.deepseek_model,
                prompt_summary=(
                    "Imported legacy advisory; original prompt and token metrics were not retained."
                ),
                advisory=str(advisory)[:12000],
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                duration_ms=None,
                status="COMPLETED",
                error_message=None,
                created_at=as_datetime(old.get("created_at"), now),
            )
        )
        counts["ai_analyses"] += 1

    return counts


async def import_rows(data: dict[str, list[dict]], dry_run: bool) -> dict[str, int]:
    async with SessionLocal() as session:
        transaction = await session.begin()
        try:
            counts = await import_in_transaction(session, data)
            if dry_run:
                await transaction.rollback()
            else:
                await transaction.commit()
            return counts
        except BaseException:
            if transaction.is_active:
                await transaction.rollback()
            raise


async def run(source: Path, backup_dir: Path | None, dry_run: bool) -> None:
    if not settings.database_url.startswith(
        ("postgresql://", "postgresql+asyncpg://")
    ):
        raise RuntimeError(
            "Set DATABASE_URL to the PostgreSQL target; SQLite is only the read-only source."
        )
    source = source.resolve()
    legacy_data = read_legacy_database(source)
    backup = None if dry_run else create_backup(source, backup_dir)
    counts = await import_rows(legacy_data, dry_run)
    if backup:
        print(f"SQLite backup created: {backup}")
    print("Dry run; no PostgreSQL rows committed." if dry_run else "Import committed.")
    print(json.dumps(counts, indent=2))
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("wao.db"))
    parser.add_argument("--backup-dir", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.source, args.backup_dir, args.dry_run))


if __name__ == "__main__":
    main()
