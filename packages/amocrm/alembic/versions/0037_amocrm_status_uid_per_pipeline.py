"""Статусы воронки: uid с pipeline_external_id (fix коллизии status_id 142).

Revision ID: 0037
Revises: 0036
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: Union[str, None] = "0036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Старый формат: amo_status_142. Новый: amo_status_{pipeline_ext}_142.
_OLD_STATUS_UID = r"^(amo|kommo)_status_([0-9]+)$"
_NEW_STATUS_UID = r"^(amo|kommo)_status_([0-9]+)_([0-9]+)$"


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE amocrm_leads_history h
            SET status_after_uid = h.account_key || '_status_' || p.external_id::text
                || '_' || substring(h.status_after_uid from '_status_([0-9]+)$')
            FROM amocrm_pipelines p
            WHERE h.pipeline_uid = p.uid
              AND h.status_after_uid ~ :old_pat
              AND h.status_after_uid !~ :new_pat
            """
        ).bindparams(old_pat=_OLD_STATUS_UID, new_pat=_NEW_STATUS_UID)
    )
    op.execute(
        sa.text(
            """
            UPDATE amocrm_leads_history h
            SET status_before_uid = h.account_key || '_status_' || p.external_id::text
                || '_' || substring(h.status_before_uid from '_status_([0-9]+)$')
            FROM amocrm_pipelines p
            WHERE h.pipeline_uid = p.uid
              AND h.status_before_uid ~ :old_pat
              AND h.status_before_uid !~ :new_pat
            """
        ).bindparams(old_pat=_OLD_STATUS_UID, new_pat=_NEW_STATUS_UID)
    )
    op.execute(
        sa.text(
            """
            UPDATE amocrm_leads l
            SET status_uid = l.account_key || '_status_' || p.external_id::text
                || '_' || substring(l.status_uid from '_status_([0-9]+)$')
            FROM amocrm_pipelines p
            WHERE l.pipeline_uid = p.uid
              AND l.status_uid ~ :old_pat
              AND l.status_uid !~ :new_pat
            """
        ).bindparams(old_pat=_OLD_STATUS_UID, new_pat=_NEW_STATUS_UID)
    )

    op.drop_constraint(
        "uq_amocrm_statuses_account_ext",
        "amocrm_pipeline_statuses",
        type_="unique",
    )
    op.execute(sa.text("DELETE FROM amocrm_pipeline_statuses"))
    op.create_unique_constraint(
        "uq_amocrm_statuses_account_pipeline_ext",
        "amocrm_pipeline_statuses",
        ["account_key", "pipeline_external_id", "external_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_amocrm_statuses_account_pipeline_ext",
        "amocrm_pipeline_statuses",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_amocrm_statuses_account_ext",
        "amocrm_pipeline_statuses",
        ["account_key", "external_id"],
    )
