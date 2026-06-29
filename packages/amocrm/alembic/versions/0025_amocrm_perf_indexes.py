"""Индексы производительности для отчётов amoCRM (ЛР/МП)

Revision ID: 0025
Revises: 0024
Create Date: 2026-05-26
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: Union[str, None] = "0024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ix_amocrm_leads_account_created уже в 0012_amocrm_tables — не дублируем
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_amocrm_notes_account_creator_created "
            "ON amocrm_notes (account_key, created_by_uid, created_at)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_amocrm_tasks_account_resp_complete "
            "ON amocrm_tasks (account_key, responsible_user_uid, complete_till) "
            "WHERE is_completed = true"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_amocrm_leads_history_account_lead_status_created "
            "ON amocrm_leads_history (account_key, lead_uid, status_after_uid, created_at)"
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_amocrm_leads_history_account_lead_status_created",
        table_name="amocrm_leads_history",
    )
    op.drop_index("ix_amocrm_tasks_account_resp_complete", table_name="amocrm_tasks")
    op.drop_index("ix_amocrm_notes_account_creator_created", table_name="amocrm_notes")
