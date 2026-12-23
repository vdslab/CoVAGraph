"""Shared model permissions and default (ADR 0083)."""

import sqlalchemy as sa
from alembic import op

revision = "a82b12c34d56"
down_revision = "c3d4e5f6a7b0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "model_policy",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("allowed", sa.JSON, nullable=False),
        sa.Column("provider", sa.String, nullable=False),
        sa.Column("model", sa.String, nullable=False),
    )


def downgrade():
    op.drop_table("model_policy")
