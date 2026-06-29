"""amocrm / kommo ETL tables

Revision ID: 0012
Revises: 0011
Create Date: 2026-05-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "amocrm_pipelines",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(512), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=True),
        sa.Column("is_main", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_pipelines_account_ext"),
    )
    op.create_index("ix_amocrm_pipelines_account_key", "amocrm_pipelines", ["account_key"])

    op.create_table(
        "amocrm_pipeline_statuses",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("pipeline_uid", sa.String(64), nullable=False),
        sa.Column("pipeline_external_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=True),
        sa.Column("color", sa.String(32), nullable=True),
        sa.Column("status_type", sa.String(32), nullable=True),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_statuses_account_ext"),
    )
    op.create_index(
        "ix_amocrm_statuses_account_pipeline",
        "amocrm_pipeline_statuses",
        ["account_key", "pipeline_uid"],
    )

    op.create_table(
        "amocrm_users",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("group_external_id", sa.BigInteger(), nullable=True),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_users_account_ext"),
    )

    op.create_table(
        "amocrm_tags",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("color", sa.String(32), nullable=True),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_tags_account_ext"),
    )

    op.create_table(
        "amocrm_custom_fields",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(512), nullable=False),
        sa.Column("code", sa.String(128), nullable=True),
        sa.Column("field_type", sa.String(64), nullable=True),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=True),
        sa.Column("is_predefined", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enums_json", postgresql.JSONB(), nullable=True),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_cf_account_ext"),
    )

    op.create_table(
        "amocrm_leads",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(512), nullable=False, server_default=""),
        sa.Column("price", sa.Numeric(18, 2), nullable=True),
        sa.Column("pipeline_uid", sa.String(64), nullable=True),
        sa.Column("status_uid", sa.String(64), nullable=True),
        sa.Column("responsible_user_uid", sa.String(64), nullable=True),
        sa.Column("source_uid", sa.String(64), nullable=True),
        sa.Column("loss_reason_uid", sa.String(64), nullable=True),
        sa.Column("source_name", sa.String(256), nullable=True),
        sa.Column("loss_reason_name", sa.String(256), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closest_task_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("labor_cost", sa.Integer(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_leads_account_ext"),
    )
    op.create_index(
        "ix_amocrm_leads_account_created",
        "amocrm_leads",
        ["account_key", "created_at"],
    )
    op.create_index(
        "ix_amocrm_leads_account_closed",
        "amocrm_leads",
        ["account_key", "closed_at"],
    )
    op.create_index(
        "ix_amocrm_leads_account_pipeline_status",
        "amocrm_leads",
        ["account_key", "pipeline_uid", "status_uid"],
    )
    op.create_index(
        "ix_amocrm_leads_account_responsible_created",
        "amocrm_leads",
        ["account_key", "responsible_user_uid", "created_at"],
    )
    op.create_index(
        "ix_amocrm_leads_account_updated",
        "amocrm_leads",
        ["account_key", "updated_at"],
    )

    op.create_table(
        "amocrm_contacts",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("responsible_user_uid", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_contacts_account_ext"),
    )

    op.create_table(
        "amocrm_companies",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(512), nullable=False, server_default=""),
        sa.Column("responsible_user_uid", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_companies_account_ext"),
    )

    op.create_table(
        "amocrm_tasks",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("entity_uid", sa.String(64), nullable=True),
        sa.Column("entity_type", sa.String(32), nullable=True),
        sa.Column("responsible_user_uid", sa.String(64), nullable=True),
        sa.Column("task_type_external_id", sa.BigInteger(), nullable=True),
        sa.Column("is_completed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("complete_till", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration", sa.Integer(), nullable=True),
        sa.Column("text", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_tasks_account_ext"),
    )

    op.create_table(
        "amocrm_entity_links",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("from_entity_uid", sa.String(64), nullable=False),
        sa.Column("from_entity_type", sa.String(32), nullable=False),
        sa.Column("to_entity_uid", sa.String(64), nullable=False),
        sa.Column("to_entity_type", sa.String(32), nullable=False),
        sa.Column("is_main_contact", sa.Boolean(), nullable=True),
        sa.UniqueConstraint(
            "account_key",
            "from_entity_uid",
            "to_entity_uid",
            "to_entity_type",
            name="uq_amocrm_entity_links_edge",
        ),
    )

    op.create_table(
        "amocrm_entity_tags",
        sa.Column("entity_uid", sa.String(64), primary_key=True),
        sa.Column("tag_uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
    )

    op.create_table(
        "amocrm_custom_field_values",
        sa.Column("entity_uid", sa.String(64), primary_key=True),
        sa.Column("field_uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("enum_external_id", sa.BigInteger(), nullable=True),
        sa.Column("value_text", sa.Text(), nullable=True),
        sa.Column("value_number", sa.Numeric(18, 4), nullable=True),
        sa.Column("value_bool", sa.Boolean(), nullable=True),
        sa.Column("value_json", postgresql.JSONB(), nullable=True),
    )

    op.create_table(
        "amocrm_leads_history",
        sa.Column("event_uid", sa.String(80), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("lead_external_id", sa.BigInteger(), nullable=False),
        sa.Column("lead_uid", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status_before_uid", sa.String(64), nullable=True),
        sa.Column("status_after_uid", sa.String(64), nullable=True),
        sa.Column("pipeline_uid", sa.String(64), nullable=True),
        sa.Column("created_by_uid", sa.String(64), nullable=True),
    )

    op.create_table(
        "amocrm_events",
        sa.Column("uid", sa.String(80), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.String(80), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("entity_uid", sa.String(64), nullable=True),
        sa.Column("entity_type", sa.String(32), nullable=True),
        sa.Column("created_by_uid", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changes_json", postgresql.JSONB(), nullable=True),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_events_account_ext"),
    )

    op.create_table(
        "amocrm_notes",
        sa.Column("uid", sa.String(64), primary_key=True),
        sa.Column("account_key", sa.String(16), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("entity_uid", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("note_type", sa.String(32), nullable=False),
        sa.Column("duration_sec", sa.Integer(), nullable=True),
        sa.Column("call_source", sa.String(64), nullable=True),
        sa.Column("responsible_user_uid", sa.String(64), nullable=True),
        sa.Column("created_by_uid", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("account_key", "external_id", name="uq_amocrm_notes_account_ext"),
    )

    op.create_table(
        "amocrm_sync_cursors",
        sa.Column("account_key", sa.String(16), primary_key=True),
        sa.Column("entity", sa.String(32), primary_key=True),
        sa.Column("last_updated_at", sa.BigInteger(), nullable=True),
    )


def downgrade() -> None:
    for table in (
        "amocrm_sync_cursors",
        "amocrm_notes",
        "amocrm_events",
        "amocrm_leads_history",
        "amocrm_custom_field_values",
        "amocrm_entity_tags",
        "amocrm_entity_links",
        "amocrm_tasks",
        "amocrm_companies",
        "amocrm_contacts",
        "amocrm_leads",
        "amocrm_custom_fields",
        "amocrm_tags",
        "amocrm_users",
        "amocrm_pipeline_statuses",
        "amocrm_pipelines",
    ):
        op.drop_table(table)
