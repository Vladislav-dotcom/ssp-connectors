"""ORM-модели данных amoCRM / Kommo."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class AmoCrmPipeline(Base):
    __tablename__ = "amocrm_pipelines"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    sort: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_main: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_pipelines_account_ext"),
    )


class AmoCrmPipelineStatus(Base):
    __tablename__ = "amocrm_pipeline_statuses"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    pipeline_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    pipeline_external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    sort: Mapped[int | None] = mapped_column(Integer, nullable=True)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status_type: Mapped[str | None] = mapped_column(String(32), nullable=True)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_statuses_account_ext"),
        Index("ix_amocrm_statuses_account_pipeline", "account_key", "pipeline_uid"),
    )


class AmoCrmUser(Base):
    __tablename__ = "amocrm_users"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    group_external_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    group_name: Mapped[str | None] = mapped_column(String(256), nullable=True)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_users_account_ext"),
    )


class AmoCrmTag(Base):
    __tablename__ = "amocrm_tags"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_tags_account_ext"),
    )


class AmoCrmCustomField(Base):
    __tablename__ = "amocrm_custom_fields"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    field_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sort: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_predefined: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    enums_json: Mapped[list | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_cf_account_ext"),
    )


class AmoCrmLead(Base):
    __tablename__ = "amocrm_leads"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    pipeline_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    responsible_user_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    loss_reason_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    loss_reason_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closest_task_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    labor_cost: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_leads_account_ext"),
        Index("ix_amocrm_leads_account_created", "account_key", "created_at"),
        Index("ix_amocrm_leads_account_closed", "account_key", "closed_at"),
        Index("ix_amocrm_leads_account_pipeline_status", "account_key", "pipeline_uid", "status_uid"),
        Index(
            "ix_amocrm_leads_account_responsible_created",
            "account_key",
            "responsible_user_uid",
            "created_at",
        ),
        Index("ix_amocrm_leads_account_updated", "account_key", "updated_at"),
    )


class AmoCrmContact(Base):
    __tablename__ = "amocrm_contacts"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    responsible_user_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_contacts_account_ext"),
        Index("ix_amocrm_contacts_account_updated", "account_key", "updated_at"),
    )


class AmoCrmCompany(Base):
    __tablename__ = "amocrm_companies"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    responsible_user_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_companies_account_ext"),
        Index("ix_amocrm_companies_account_updated", "account_key", "updated_at"),
    )


class AmoCrmTask(Base):
    __tablename__ = "amocrm_tasks"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entity_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    responsible_user_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    task_type_external_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    complete_till: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_tasks_account_ext"),
        Index("ix_amocrm_tasks_account_entity", "account_key", "entity_uid"),
        Index(
            "ix_amocrm_tasks_account_resp_complete",
            "account_key",
            "responsible_user_uid",
            "complete_till",
        ),
    )


class AmoCrmEntityLink(Base):
    __tablename__ = "amocrm_entity_links"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    from_entity_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    from_entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    to_entity_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    to_entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_main_contact: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "account_key",
            "from_entity_uid",
            "to_entity_uid",
            "to_entity_type",
            name="uq_amocrm_entity_links_edge",
        ),
        Index("ix_amocrm_links_account_from", "account_key", "from_entity_uid"),
        Index("ix_amocrm_links_account_to", "account_key", "to_entity_uid", "to_entity_type"),
    )


class AmoCrmEntityTag(Base):
    __tablename__ = "amocrm_entity_tags"

    entity_uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    tag_uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)

    __table_args__ = (Index("ix_amocrm_entity_tags_account_tag", "account_key", "tag_uid"),)


class AmoCrmCustomFieldValue(Base):
    __tablename__ = "amocrm_custom_field_values"

    entity_uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    field_uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    enum_external_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_number: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    value_bool: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    value_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        Index("ix_amocrm_cfv_entity", "entity_uid"),
        Index("ix_amocrm_cfv_account_field_entity", "account_key", "field_uid", "entity_uid"),
    )


class AmoCrmLeadsHistory(Base):
    __tablename__ = "amocrm_leads_history"

    event_uid: Mapped[str] = mapped_column(String(80), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    lead_external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    lead_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status_before_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status_after_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pipeline_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_amocrm_lh_account_lead_created", "account_key", "lead_uid", "created_at"),
        Index("ix_amocrm_lh_account_status_after_created", "account_key", "status_after_uid", "created_at"),
        Index("ix_amocrm_lh_account_created", "account_key", "created_at"),
    )


class AmoCrmEvent(Base):
    __tablename__ = "amocrm_events"

    uid: Mapped[str] = mapped_column(String(80), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[str] = mapped_column(String(80), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    changes_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_events_account_ext"),
        Index("ix_amocrm_events_account_created", "account_key", "created_at"),
        Index("ix_amocrm_events_account_entity_created", "account_key", "entity_uid", "created_at"),
        Index("ix_amocrm_events_account_type_created", "account_key", "event_type", "created_at"),
        Index(
            "ix_amocrm_events_account_creator_created",
            "account_key",
            "created_by_uid",
            "created_at",
        ),
    )


class AmoCrmNote(Base):
    __tablename__ = "amocrm_notes"

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entity_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    note_type: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    call_status: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    call_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    responsible_user_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("account_key", "external_id", name="uq_amocrm_notes_account_ext"),
        Index("ix_amocrm_notes_account_created", "account_key", "created_at"),
        Index("ix_amocrm_notes_account_entity_created", "account_key", "entity_uid", "created_at"),
        Index("ix_amocrm_notes_account_type_created", "account_key", "note_type", "created_at"),
        Index(
            "ix_amocrm_notes_account_status_created_calls",
            "account_key",
            "call_status",
            "created_at",
            postgresql_where="note_type IN ('call_in', 'call_out')",
        ),
    )


class AmoCrmSyncCursor(Base):
    __tablename__ = "amocrm_sync_cursors"

    account_key: Mapped[str] = mapped_column(String(16), primary_key=True)
    entity: Mapped[str] = mapped_column(String(32), primary_key=True)
    last_updated_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
