"""ORM: данные Google Ads."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class GadsCampaign(Base):
    """Справочник кампаний."""

    __tablename__ = "gads_campaigns"
    __table_args__ = (
        UniqueConstraint("id", "customer_id", name="uq_gads_campaign"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(16), primary_key=True, default="")
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    channel_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GadsAdGroup(Base):
    """Справочник групп объявлений."""

    __tablename__ = "gads_ad_groups"
    __table_args__ = (
        UniqueConstraint("id", "customer_id", name="uq_gads_ad_group"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(16), primary_key=True, default="")
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GadsAd(Base):
    """Справочник объявлений (ad_group_ad)."""

    __tablename__ = "gads_ads"
    __table_args__ = (
        UniqueConstraint("ad_id", "customer_id", name="uq_gads_ad"),
    )

    ad_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(16), primary_key=True, default="")
    ad_group_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    ad_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    text_fields: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GadsAdStatsDaily(Base):
    """Дневная статистика по объявлениям (GAQL ad_group_ad + segments.date)."""

    __tablename__ = "gads_ad_stats_daily"
    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "report_date",
            "ad_id",
            name="uq_gads_ad_stats_daily",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    ad_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    ad_group_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    campaign_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ad_network_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    impressions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    ctr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    avg_cpc: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    avg_cpm: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    conversions: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    conversions_value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    cost_per_conversion: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    all_conversions: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    interactions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GadsSyncCursor(Base):
    """Курсор инкрементальной синхронизации."""

    __tablename__ = "gads_sync_cursors"
    __table_args__ = (
        UniqueConstraint("customer_id", "cursor_key", name="uq_gads_cursor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    cursor_key: Mapped[str] = mapped_column(String(64), nullable=False)
    last_synced_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
