"""Add presentation_mode to chats

How a chat shows ask_user questions and tuning panels: `ui` draws the choice
card and the panel, `text` writes the same content as numbered text (ADR 0069).
Fixed when the chat is created. Existing chats are `ui`.

Revision ID: b2c3d4e5f6a9
Revises: a1b2c3d4e5f8
Create Date: 2026-12-14 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a9"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    chat_columns = {c["name"] for c in inspector.get_columns("chats")}

    if "presentation_mode" not in chat_columns:
        op.add_column(
            "chats",
            sa.Column(
                "presentation_mode",
                sa.String(),
                nullable=False,
                server_default="ui",
            ),
        )


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    chat_columns = {c["name"] for c in inspector.get_columns("chats")}

    if "presentation_mode" in chat_columns:
        op.drop_column("chats", "presentation_mode")
