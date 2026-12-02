from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSON_DOCUMENT = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("employee_number", name="uq_employees_employee_number"),
        UniqueConstraint("email", name="uq_employees_email"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    employee_number: Mapped[str] = mapped_column(String(64), index=True)
    first_name: Mapped[str] = mapped_column(String(128))
    last_name: Mapped[str] = mapped_column(String(128), default="")
    email: Mapped[str] = mapped_column(String(255), index=True)
    department: Mapped[str] = mapped_column(String(128))
    position: Mapped[str] = mapped_column(String(128))
    manager_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("employees.id", ondelete="SET NULL"), index=True
    )
    hire_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    termination_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    employment_status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    manager: Mapped[Employee | None] = relationship(
        "Employee", remote_side="Employee.id", back_populates="direct_reports"
    )
    direct_reports: Mapped[list[Employee]] = relationship(
        "Employee", back_populates="manager"
    )
    workflows: Mapped[list[Workflow]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )
    resources: Mapped[list[Resource]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("provider", name="uq_applications_provider"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(128))
    provider: Mapped[str] = mapped_column(String(64), index=True)
    category: Mapped[str] = mapped_column(String(64), default="OTHER")
    publisher: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sanction_status: Mapped[str] = mapped_column(String(24), default="IN_REVIEW", index=True)
    owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    subscriptions: Mapped[list[Subscription]] = relationship(
        back_populates="application", cascade="save-update, merge"
    )
    license_assignments: Mapped[list[LicenseAssignment]] = relationship(
        back_populates="application", cascade="save-update, merge"
    )
    spend_records: Mapped[list[SpendRecord]] = relationship(
        back_populates="application", cascade="save-update, merge"
    )


class Workflow(Base):
    __tablename__ = "workflows"
    __table_args__ = (
        Index("ix_workflows_employee_created", "employee_id", "created_at"),
        Index("ix_workflows_status_created", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    employee_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("employees.id", ondelete="RESTRICT"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    risk_level: Mapped[str] = mapped_column(String(32), default="LOW")
    risk_findings: Mapped[list] = mapped_column(JSON_DOCUMENT, default=list)
    execution_mode: Mapped[str] = mapped_column(String(32), default="simulation")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state_json: Mapped[dict] = mapped_column(JSON_DOCUMENT, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    employee: Mapped[Employee] = relationship(back_populates="workflows")
    resources: Mapped[list[Resource]] = relationship(back_populates="workflow")
    actions: Mapped[list[WorkflowAction]] = relationship(
        back_populates="workflow", cascade="all, delete-orphan"
    )
    approvals: Mapped[list[Approval]] = relationship(
        back_populates="workflow", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list[AuditLog]] = relationship(
        back_populates="workflow", cascade="all, delete-orphan"
    )
    ai_analyses: Mapped[list[AIAnalysis]] = relationship(
        back_populates="workflow", cascade="all, delete-orphan"
    )


class Resource(Base):
    __tablename__ = "resources"
    __table_args__ = (
        UniqueConstraint(
            "workflow_id", "provider", "external_id",
            name="uq_resources_workflow_provider_external",
        ),
        Index("ix_resources_workflow_provider", "workflow_id", "provider"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    employee_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), index=True
    )
    workflow_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workflows.id", ondelete="SET NULL"), nullable=True
    )
    provider: Mapped[str] = mapped_column(
        String(64), ForeignKey("applications.provider", ondelete="RESTRICT"), index=True
    )
    external_id: Mapped[str] = mapped_column(String(255))
    resource_type: Mapped[str] = mapped_column(String(64))
    access_level: Mapped[str] = mapped_column(String(64), default="STANDARD")
    ownership_type: Mapped[str] = mapped_column(String(32), default="PERSONAL")
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE")
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSON_DOCUMENT, default=dict)

    employee: Mapped[Employee] = relationship(back_populates="resources")
    workflow: Mapped[Workflow | None] = relationship(back_populates="resources")
    actions: Mapped[list[WorkflowAction]] = relationship(back_populates="resource")


class WorkflowAction(Base):
    __tablename__ = "actions"
    __table_args__ = (
        UniqueConstraint(
            "workflow_id", "action_type", "resource_id",
            name="uq_actions_workflow_type_resource",
        ),
        Index("ix_actions_workflow_created", "workflow_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE"), index=True
    )
    resource_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("resources.id", ondelete="SET NULL"), nullable=True
    )
    action_type: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="PROPOSED")
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True)
    execution_result: Mapped[dict] = mapped_column(JSON_DOCUMENT, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    workflow: Mapped[Workflow] = relationship(back_populates="actions")
    resource: Mapped[Resource | None] = relationship(back_populates="actions")
    approvals: Mapped[list[Approval]] = relationship(back_populates="action")


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_decision_created", "decision", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE"), index=True
    )
    action_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("actions.id", ondelete="SET NULL"), nullable=True
    )
    approver_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decision: Mapped[str] = mapped_column(String(32), default="PENDING")
    comment: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    workflow: Mapped[Workflow] = relationship(back_populates="approvals")
    action: Mapped[WorkflowAction | None] = relationship(back_populates="approvals")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_workflow_timestamp", "workflow_id", "timestamp"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    employee_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("employees.id", ondelete="RESTRICT"),
        nullable=True, index=True,
    )
    event_type: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(128))
    details: Mapped[dict] = mapped_column(JSON_DOCUMENT, default=dict)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    execution_status: Mapped[str] = mapped_column(String(32), default="UNKNOWN")

    workflow: Mapped[Workflow | None] = relationship(back_populates="audit_logs")


class AIAnalysis(Base):
    __tablename__ = "ai_analyses"
    __table_args__ = (
        UniqueConstraint(
            "workflow_id", "provider", "model",
            name="uq_ai_analysis_workflow_provider_model",
        ),
        Index("ix_ai_analyses_created", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    prompt_summary: Mapped[str] = mapped_column(String(1000), default="")
    advisory: Mapped[str | None] = mapped_column(String(12000), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    error_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    workflow: Mapped[Workflow] = relationship(back_populates="ai_analyses")


class AssistantMemory(Base):
    __tablename__ = "assistant_memories"
    __table_args__ = (
        UniqueConstraint("user_id", "content", name="uq_assistant_memories_user_content"),
        Index("ix_assistant_memories_user_created", "user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (Index("ix_subscriptions_renewal", "renewal_date"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="RESTRICT"), index=True
    )
    plan: Mapped[str] = mapped_column(String(128))
    cost_per_seat: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    billing_cycle: Mapped[str] = mapped_column(String(16), default="ANNUAL")
    renewal_date: Mapped[date] = mapped_column(Date)
    seats_purchased: Mapped[int] = mapped_column(default=1)
    notice_days: Mapped[int] = mapped_column(default=30)
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    application: Mapped[Application] = relationship(back_populates="subscriptions")


class LicenseAssignment(Base):
    __tablename__ = "license_assignments"
    __table_args__ = (
        UniqueConstraint("application_id", "employee_id", name="uq_license_app_employee"),
        Index("ix_license_activity_status", "status", "last_activity_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="RESTRICT"), index=True
    )
    employee_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("employees.id", ondelete="RESTRICT"), index=True
    )
    last_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    application: Mapped[Application] = relationship(back_populates="license_assignments")
    employee: Mapped[Employee] = relationship()


class SpendRecord(Base):
    __tablename__ = "spend_records"
    __table_args__ = (Index("ix_spend_application_date", "application_id", "recorded_on"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="RESTRICT"), index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    recorded_on: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(64), default="MANUAL")
    department: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    application: Mapped[Application] = relationship(back_populates="spend_records")


class DiscoveryScan(Base):
    __tablename__ = "discovery_scans"
    __table_args__ = (Index("ix_discovery_scans_created", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    source: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(24), default="SIMULATION")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(24), default="COMPLETED")
    finding_count: Mapped[int] = mapped_column(default=0)

    findings: Mapped[list[ShadowFinding]] = relationship(back_populates="scan")


class ShadowFinding(Base):
    __tablename__ = "shadow_findings"
    __table_args__ = (
        Index("ix_shadow_findings_status_risk", "status", "risk_score"),
        Index("ix_shadow_findings_ai_status", "is_ai_tool", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    scan_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("discovery_scans.id", ondelete="RESTRICT"), index=True
    )
    application_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="RESTRICT"),
        nullable=True, index=True
    )
    application_name: Mapped[str] = mapped_column(String(128))
    provider_key: Mapped[str] = mapped_column(String(64), index=True)
    category: Mapped[str] = mapped_column(String(64), default="OTHER")
    tool_nature: Mapped[str] = mapped_column(String(128), default="Unknown SaaS tool")
    risk_summary: Mapped[str] = mapped_column(String(1000), default="")
    source: Mapped[str] = mapped_column(String(64))
    affected_users: Mapped[list[str]] = mapped_column(JSON_DOCUMENT, default=list)
    data_scopes: Mapped[list[str]] = mapped_column(JSON_DOCUMENT, default=list)
    is_ai_tool: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    risk_score: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(24), default="NEW", index=True)
    decision_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decision_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    scan: Mapped[DiscoveryScan] = relationship(back_populates="findings")
    application: Mapped[Application | None] = relationship()


class ShadowAuditLog(Base):
    __tablename__ = "shadow_it_audit_logs"
    __table_args__ = (Index("ix_shadow_audit_finding_created", "finding_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    finding_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("shadow_findings.id", ondelete="RESTRICT"), index=True
    )
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON_DOCUMENT, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
