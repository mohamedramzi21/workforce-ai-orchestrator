from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.agents.shadow_it import shadow_it_graph
from app.connectors.discovery import SimulatedDiscoveryConnector
from app.core.config import settings
from app.db.models import Application, DiscoveryScan, ShadowAuditLog, ShadowFinding
from app.db.session import SessionLocal
from app.saas.rules import risk_band, risk_score


def _finding_record(finding: ShadowFinding) -> dict[str, Any]:
    return {
        "id": finding.id,
        "scan_id": finding.scan_id,
        "application_id": finding.application_id,
        "application_name": finding.application_name,
        "provider_key": finding.provider_key,
        "category": finding.category,
        "tool_nature": finding.tool_nature,
        "risk_summary": finding.risk_summary,
        "source": finding.source,
        "affected_users": finding.affected_users or [],
        "data_scopes": finding.data_scopes or [],
        "is_ai_tool": finding.is_ai_tool,
        "risk_score": finding.risk_score,
        "risk_band": risk_band(finding.risk_score),
        "status": finding.status,
        "decision_by": finding.decision_by,
        "decision_at": finding.decision_at,
        "detected_at": finding.detected_at,
    }


async def run_simulated_scan() -> dict[str, Any]:
    if settings.execution_mode.casefold() != "simulation":
        raise RuntimeError("Shadow IT discovery is simulation-only in this release.")

    observations = await SimulatedDiscoveryConnector().scan_sources()
    async with SessionLocal() as session:
        catalog_rows = await session.scalars(select(Application))
        catalog = {application.provider: application for application in catalog_rows.all()}

    prepared = []
    for observation in observations:
        application = catalog.get(observation["provider_key"])
        enriched = {
            **observation,
            "is_declared": application is not None
            and application.sanction_status == "SANCTIONED",
        }
        classified = await shadow_it_graph.ainvoke(
            {"observation": enriched},
            config={
                "run_name": "wao.shadow_it.classification",
                "tags": ["wao", "shadow-it", "simulation"],
                "metadata": {"component": "shadow-it", "source": observation["source"]},
            },
        )
        classification = classified["classification"]
        score = risk_score(
            len(observation["affected_users"]),
            observation["data_scopes"],
            is_declared=enriched["is_declared"],
            is_ai_tool=observation["is_ai_tool"],
        )
        prepared.append(
            {
                "application": application,
                "observation": observation,
                "classification": classification,
                "risk_score": score,
                "initial_status": "ACCEPTED" if enriched["is_declared"] else "NEW",
            }
        )

    scans: dict[str, DiscoveryScan] = {}
    findings: list[ShadowFinding] = []
    async with SessionLocal() as session, session.begin():
        for item in prepared:
            observation = item["observation"]
            source = observation["source"]
            scan = scans.get(source)
            if scan is None:
                scan = DiscoveryScan(
                    id=uuid4(),
                    source=source,
                    mode="SIMULATION",
                    status="COMPLETED",
                    finding_count=0,
                )
                session.add(scan)
                scans[source] = scan
                await session.flush()
            application = item["application"]
            classification = item["classification"]
            finding = ShadowFinding(
                id=uuid4(),
                scan_id=scan.id,
                application_id=application.id if application else None,
                application_name=observation["application_name"],
                provider_key=observation["provider_key"],
                category=classification["category"],
                tool_nature=classification["tool_nature"],
                risk_summary=classification["risk_summary"],
                source=source,
                affected_users=list(observation["affected_users"]),
                data_scopes=list(observation["data_scopes"]),
                is_ai_tool=bool(observation["is_ai_tool"]),
                risk_score=item["risk_score"],
                status=item["initial_status"],
                detected_at=datetime.now(UTC),
            )
            session.add(finding)
            findings.append(finding)
            session.add(
                ShadowAuditLog(
                    id=uuid4(),
                    finding_id=finding.id,
                    actor="simulation",
                    action="SCAN_DETECTED",
                    details={
                        "source": source,
                        "status": item["initial_status"],
                        "risk_score": item["risk_score"],
                    },
                )
            )
            scan.finding_count += 1
        await session.flush()
        for scan in scans.values():
            await session.refresh(scan)
        for finding in findings:
            await session.refresh(finding)

    return {
        "scans": [
            {
                "id": scan.id,
                "source": scan.source,
                "mode": scan.mode,
                "created_at": scan.created_at,
                "status": scan.status,
                "finding_count": scan.finding_count,
            }
            for scan in scans.values()
        ],
        "findings": [_finding_record(finding) for finding in findings],
    }


async def query_findings(
    *, status: str | None = None, risk: str | None = None, ai_tool: bool | None = None
) -> list[dict[str, Any]]:
    async with SessionLocal() as session:
        statement = select(ShadowFinding).order_by(ShadowFinding.detected_at.desc())
        if status:
            statement = statement.where(ShadowFinding.status == status.upper())
        if ai_tool is not None:
            statement = statement.where(ShadowFinding.is_ai_tool == ai_tool)
        rows = (await session.scalars(statement)).all()
    records = [_finding_record(finding) for finding in rows]
    if risk:
        records = [record for record in records if record["risk_band"] == risk.upper()]
    return records


async def decide_finding(finding_id, decision: str, actor: str, comment: str | None):
    async with SessionLocal() as session, session.begin():
        finding = await session.get(ShadowFinding, finding_id)
        if finding is None:
            return None
        previous_status = finding.status
        target = {"ACCEPT": "ACCEPTED", "BLOCK": "BLOCKED", "REVIEW": "IN_REVIEW"}[decision]
        finding.status = target
        finding.decision_by = actor
        finding.decision_at = datetime.now(UTC)
        if decision == "ACCEPT":
            application = await session.scalar(
                select(Application).where(Application.provider == finding.provider_key)
            )
            if application is None:
                application = Application(
                    id=uuid4(),
                    name=finding.application_name,
                    provider=finding.provider_key,
                    category=finding.category,
                    sanction_status="SANCTIONED",
                    owner=actor,
                )
                session.add(application)
                await session.flush()
            else:
                application.sanction_status = "SANCTIONED"
                application.category = finding.category
                application.owner = application.owner or actor
            finding.application_id = application.id
        session.add(
            ShadowAuditLog(
                id=uuid4(),
                finding_id=finding.id,
                actor=actor,
                action=target,
                details={
                    "previous_status": previous_status,
                    "decision": decision,
                    "comment": comment,
                    "risk_score": finding.risk_score,
                },
            )
        )
        await session.flush()
        await session.refresh(finding)
        return _finding_record(finding)
