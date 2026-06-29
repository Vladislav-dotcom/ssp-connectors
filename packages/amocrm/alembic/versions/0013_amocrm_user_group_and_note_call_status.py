"""amocrm users group_name and notes call_status

Revision ID: 0013
Revises: 0012
Create Date: 2026-05-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "amocrm_users",
        sa.Column("group_name", sa.String(length=256), nullable=True),
    )
    op.add_column(
        "amocrm_notes",
        sa.Column("call_status", sa.SmallInteger(), nullable=True),
    )
    op.create_index(
        "ix_amocrm_notes_account_status_created_calls",
        "amocrm_notes",
        ["account_key", "call_status", "created_at"],
        postgresql_where=sa.text("note_type IN ('call_in', 'call_out')"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_amocrm_notes_account_status_created_calls",
        table_name="amocrm_notes",
    )
    op.drop_column("amocrm_notes", "call_status")
    op.drop_column("amocrm_users", "group_name")
