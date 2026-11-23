"""Add SaaS management and Shadow IT inventory tables.

Revision ID: 0003_saas_shadow_it
Revises: 0002_resource_workflow_history
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003_saas_shadow_it"
down_revision = "0002_resource_workflow_history"
branch_labels = None
depends_on = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("applications", sa.Column("category", sa.String(64), nullable=False, server_default="OTHER"))
    op.add_column("applications", sa.Column("publisher", sa.String(128), nullable=True))
    op.add_column("applications", sa.Column("sanction_status", sa.String(24), nullable=False, server_default="IN_REVIEW"))
    op.add_column("applications", sa.Column("owner", sa.String(128), nullable=True))
    op.create_index("ix_applications_sanction_status", "applications", ["sanction_status"])
    op.execute(sa.text("UPDATE applications SET category=CASE provider WHEN 'slack' THEN 'COLLABORATION' WHEN 'google_workspace' THEN 'PRODUCTIVITY' ELSE 'DEVELOPMENT' END, sanction_status='SANCTIONED', owner='IT'"))

    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("plan", sa.String(128), nullable=False),
        sa.Column("cost_per_seat", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("billing_cycle", sa.String(16), nullable=False),
        sa.Column("renewal_date", sa.Date(), nullable=False),
        sa.Column("seats_purchased", sa.Integer(), nullable=False),
        sa.Column("notice_days", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_subscriptions_application_id", "subscriptions", ["application_id"])
    op.create_index("ix_subscriptions_renewal", "subscriptions", ["renewal_date"])
    op.create_index("ix_subscriptions_status", "subscriptions", ["status"])

    op.create_table(
        "license_assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("application_id", "employee_id", name="uq_license_app_employee"),
    )
    op.create_index("ix_license_assignments_application_id", "license_assignments", ["application_id"])
    op.create_index("ix_license_assignments_employee_id", "license_assignments", ["employee_id"])
    op.create_index("ix_license_assignments_status", "license_assignments", ["status"])
    op.create_index("ix_license_activity_status", "license_assignments", ["status", "last_activity_at"])

    op.create_table(
        "spend_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("recorded_on", sa.Date(), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("department", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_spend_records_application_id", "spend_records", ["application_id"])
    op.create_index("ix_spend_application_date", "spend_records", ["application_id", "recorded_on"])

    op.create_table(
        "discovery_scans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("mode", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("finding_count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_discovery_scans_created", "discovery_scans", ["created_at"])

    op.create_table(
        "shadow_findings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scan_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=True),
        sa.Column("application_name", sa.String(128), nullable=False),
        sa.Column("provider_key", sa.String(64), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("tool_nature", sa.String(128), nullable=False),
        sa.Column("risk_summary", sa.String(1000), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("affected_users", JSON_DOCUMENT, nullable=False),
        sa.Column("data_scopes", JSON_DOCUMENT, nullable=False),
        sa.Column("is_ai_tool", sa.Boolean(), nullable=False),
        sa.Column("risk_score", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("decision_by", sa.String(128), nullable=True),
        sa.Column("decision_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["scan_id"], ["discovery_scans.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_shadow_findings_scan_id", "shadow_findings", ["scan_id"])
    op.create_index("ix_shadow_findings_application_id", "shadow_findings", ["application_id"])
    op.create_index("ix_shadow_findings_provider_key", "shadow_findings", ["provider_key"])
    op.create_index("ix_shadow_findings_is_ai_tool", "shadow_findings", ["is_ai_tool"])
    op.create_index("ix_shadow_findings_status", "shadow_findings", ["status"])
    op.create_index("ix_shadow_findings_status_risk", "shadow_findings", ["status", "risk_score"])
    op.create_index("ix_shadow_findings_ai_status", "shadow_findings", ["is_ai_tool", "status"])

    op.create_table(
        "shadow_it_audit_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("details", JSON_DOCUMENT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["finding_id"], ["shadow_findings.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_shadow_it_audit_logs_finding_id", "shadow_it_audit_logs", ["finding_id"])
    op.create_index("ix_shadow_audit_finding_created", "shadow_it_audit_logs", ["finding_id", "created_at"])


def downgrade() -> None:
    op.drop_table("shadow_it_audit_logs")
    op.drop_table("shadow_findings")
    op.drop_table("discovery_scans")
    op.drop_table("spend_records")
    op.drop_table("license_assignments")
    op.drop_table("subscriptions")
    op.drop_index("ix_applications_sanction_status", table_name="applications")
    op.drop_column("applications", "owner")
    op.drop_column("applications", "sanction_status")
    op.drop_column("applications", "publisher")
    op.drop_column("applications", "category")
