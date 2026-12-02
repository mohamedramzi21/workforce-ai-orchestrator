"""Add user-scoped assistant memory notes.

Revision ID: 0005_assistant_memory
Revises: 0004_assistant_read_audit
"""

import sqlalchemy as sa

from alembic import op

revision = "0005_assistant_memory"
down_revision = "0004_assistant_read_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_memories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("content", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "content", name="uq_assistant_memories_user_content"),
    )
    op.create_index(
        "ix_assistant_memories_user_created",
        "assistant_memories",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_assistant_memories_user_created", table_name="assistant_memories")
    op.drop_table("assistant_memories")
