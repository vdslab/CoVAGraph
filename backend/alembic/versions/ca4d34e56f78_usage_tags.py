"""Named moments that split LLM spending (ADR 0093)."""

import sqlalchemy as sa
from alembic import op

revision = "ca4d34e56f78"
down_revision = "b93c23d45e67"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "usage_tags",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
    )
    op.create_index("ix_usage_tags_starts_at", "usage_tags", ["starts_at"])


def downgrade():
    op.drop_index("ix_usage_tags_starts_at", table_name="usage_tags")
    op.drop_table("usage_tags")
