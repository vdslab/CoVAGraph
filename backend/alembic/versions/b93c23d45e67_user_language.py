"""The language of an account's screens (ADR 0085)."""

import sqlalchemy as sa
from alembic import op

revision = "b93c23d45e67"
down_revision = "a82b12c34d56"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column("language", sa.String, nullable=False, server_default="ja"),
    )


def downgrade():
    op.drop_column("users", "language")
