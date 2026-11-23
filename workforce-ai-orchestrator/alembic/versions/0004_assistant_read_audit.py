"""Allow audit events for assistant data access outside workflows.

Revision ID: 0004_assistant_read_audit
Revises: 0003_saas_shadow_it
"""

import sqlalchemy as sa

from alembic import op

revision = "0004_assistant_read_audit"
down_revision = "0003_saas_shadow_it"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.alter_column(
            "workflow_id",
            existing_type=sa.Uuid(),
            existing_nullable=False,
            nullable=True,
        )
        batch_op.alter_column(
            "employee_id",
            existing_type=sa.Uuid(),
            existing_nullable=False,
            nullable=True,
        )


def downgrade() -> None:
    connection = op.get_bind()
    null_access_logs = connection.scalar(
        sa.text(
            "SELECT count(*) FROM audit_logs "
            "WHERE workflow_id IS NULL OR employee_id IS NULL"
        )
    )
    if null_access_logs:
        raise RuntimeError(
            "Cannot downgrade while assistant access audit records have no workflow or employee."
        )

    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.alter_column(
            "workflow_id",
            existing_type=sa.Uuid(),
            existing_nullable=True,
            nullable=False,
        )
        batch_op.alter_column(
            "employee_id",
            existing_type=sa.Uuid(),
            existing_nullable=True,
            nullable=False,
        )
