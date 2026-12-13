"""Pictures of the canvas on view versions (ADR 0064).

Revision ID: a1b2c3d4e5f8
Revises: e3f4a5b6c7d8
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f8"
down_revision: Union[str, Sequence[str], None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("view_versions", sa.Column("image", sa.LargeBinary(), nullable=True))
    op.add_column(
        "view_versions", sa.Column("image_type", sa.String(length=32), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("view_versions", "image_type")
    op.drop_column("view_versions", "image")
