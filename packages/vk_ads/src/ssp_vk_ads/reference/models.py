"""ORM: данные VK Ads (myTarget API v2).

Иерархия UI ↔ API:
- ad_plan — кампания (верхний уровень)
- campaign — группа объявлений
- banner — объявление
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    Float,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class VkAdsAdPlan(Base):
    """Справочник рекламных кампаний (ad_plan)."""

    __tablename__ = "vk_ads_ad_plans"
    __table_args__ = (
        UniqueConstraint("id", "account_key", name="uq_vk_ads_ad_plan"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_key: Mapped[str] = mapped_column(String(128), primary_key=True, default="")
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class VkAdsCampaign(Base):
    """Справочник групп объявлений (campaign)."""

    __tablename__ = "vk_ads_campaigns"
    __table_args__ = (
        UniqueConstraint("id", "account_key", name="uq_vk_ads_campaign"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_key: Mapped[str] = mapped_column(String(128), primary_key=True, default="")
    ad_plan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class VkAdsBanner(Base):
    """Справочник объявлений (banner)."""

    __tablename__ = "vk_ads_banners"
    __table_args__ = (
        UniqueConstraint("id", "account_key", name="uq_vk_ads_banner"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_key: Mapped[str] = mapped_column(String(128), primary_key=True, default="")
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    ad_group_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class VkAdsBannerStatsDaily(Base):
    """Дневная статистика по banner (metrics=base)."""

    __tablename__ = "vk_ads_banner_stats_daily"
    __table_args__ = (
        UniqueConstraint(
            "account_key",
            "report_date",
            "banner_id",
            name="uq_vk_ads_banner_stats_daily",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_key: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    banner_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    shows: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spent: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    cpm: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    cpc: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    cpa: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    ctr: Mapped[float | None] = mapped_column(Float, nullable=True)
    cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class VkAdsSyncCursor(Base):
    """Курсор инкрементальной синхронизации."""

    __tablename__ = "vk_ads_sync_cursors"
    __table_args__ = (
        UniqueConstraint("account_key", "cursor_key", name="uq_vk_ads_cursor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_key: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    cursor_key: Mapped[str] = mapped_column(String(64), nullable=False)
    last_synced_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
