"""Allow the same external account to be snapshotted by multiple workflows.

Revision ID: 0002_resource_workflow_history
Revises: 0001_initial
"""
from alembic import op

revision = "0002_resource_workflow_history"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

CONSTRAINT = "uq_resources_workflow_provider_external"


def upgrade() -> None:
    with op.batch_alter_table("resources") as batch:
        batch.drop_constraint(CONSTRAINT, type_="unique")
        batch.create_unique_constraint(
            CONSTRAINT, ["workflow_id", "provider", "external_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("resources") as batch:
        batch.drop_constraint(CONSTRAINT, type_="unique")
        batch.create_unique_constraint(
            CONSTRAINT, ["employee_id", "provider", "external_id"]
        )
