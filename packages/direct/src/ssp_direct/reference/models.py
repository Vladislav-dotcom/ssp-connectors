"""ORM: данные Яндекс.Директ."""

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


class DirectCampaign(Base):
    """Справочник кампаний."""

    __tablename__ = "direct_campaigns"
    __table_args__ = (
        UniqueConstraint("id", "client_login", name="uq_direct_campaign"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    client_login: Mapped[str] = mapped_column(String(128), primary_key=True, default="")
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DirectAdGroup(Base):
    """Справочник групп объявлений."""

    __tablename__ = "direct_ad_groups"
    __table_args__ = (
        UniqueConstraint("id", "client_login", name="uq_direct_ad_group"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    client_login: Mapped[str] = mapped_column(String(128), primary_key=True, default="")
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DirectAd(Base):
    """Справочник объявлений."""

    __tablename__ = "direct_ads"
    __table_args__ = (
        UniqueConstraint("id", "client_login", name="uq_direct_ad"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    client_login: Mapped[str] = mapped_column(String(128), primary_key=True, default="")
    ad_group_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    subtype: Mapped[str | None] = mapped_column(String(64), nullable=True)
    text_fields: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DirectAdStatsDaily(Base):
    """Дневная статистика по объявлениям (AD_PERFORMANCE_REPORT)."""

    __tablename__ = "direct_ad_stats_daily"
    __table_args__ = (
        UniqueConstraint(
            "client_login",
            "report_date",
            "ad_id",
            "ad_format",
            "campaign_type",
            "ad_network_type",
            name="uq_direct_ad_stats_daily",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_login: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    ad_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    ad_group_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    campaign_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ad_format: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    campaign_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    ad_network_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default=""
    )
    impressions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    ctr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    avg_cpc: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    avg_cpm: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    avg_impression_position: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    avg_click_position: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    avg_pageviews: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    avg_traffic_volume: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    bounce_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    bounces: Mapped[int | None] = mapped_column(Integer, nullable=True)
    conversions: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    conversion_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    cost_per_conversion: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    revenue: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    profit: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    goals_roi: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    weighted_ctr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    weighted_impressions: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    sessions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DirectSyncCursor(Base):
    """Курсор инкрементальной синхронизации."""

    __tablename__ = "direct_sync_cursors"
    __table_args__ = (
        UniqueConstraint("client_login", "cursor_key", name="uq_direct_cursor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_login: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    cursor_key: Mapped[str] = mapped_column(String(64), nullable=False)
    last_synced_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
