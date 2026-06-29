"""ORM: данные Facebook Ads (Meta Marketing API)."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class FacebookAdAccount(Base):
    """Рекламный аккаунт после discovery и фильтра по имени."""

    __tablename__ = "facebook_ad_accounts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    account_status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    timezone_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    business_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FacebookCampaign(Base):
    """Справочник кампаний."""

    __tablename__ = "facebook_campaigns"
    __table_args__ = (
        UniqueConstraint("id", "ad_account_id", name="uq_facebook_campaign"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ad_account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    effective_status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    objective: Mapped[str | None] = mapped_column(String(64), nullable=True)
    daily_budget: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lifetime_budget: Mapped[str | None] = mapped_column(String(32), nullable=True)
    start_time: Mapped[str | None] = mapped_column(String(32), nullable=True)
    stop_time: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FacebookAdSet(Base):
    """Справочник групп объявлений (ad sets)."""

    __tablename__ = "facebook_ad_sets"
    __table_args__ = (
        UniqueConstraint("id", "ad_account_id", name="uq_facebook_ad_set"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ad_account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    effective_status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    optimization_goal: Mapped[str | None] = mapped_column(String(64), nullable=True)
    billing_event: Mapped[str | None] = mapped_column(String(64), nullable=True)
    daily_budget: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lifetime_budget: Mapped[str | None] = mapped_column(String(32), nullable=True)
    start_time: Mapped[str | None] = mapped_column(String(32), nullable=True)
    end_time: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FacebookAd(Base):
    """Справочник объявлений."""

    __tablename__ = "facebook_ads"
    __table_args__ = (
        UniqueConstraint("id", "ad_account_id", name="uq_facebook_ad"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ad_account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    adset_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    effective_status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    creative_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FacebookAdStatsDaily(Base):
    """Дневная статистика Insights на уровне ad."""

    __tablename__ = "facebook_ad_stats_daily"
    __table_args__ = (
        UniqueConstraint(
            "ad_account_id",
            "report_date",
            "ad_id",
            name="uq_facebook_ad_stats_daily",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ad_account_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    ad_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    adset_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    campaign_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    adset_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ad_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    impressions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spend: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    ctr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    cpm: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    cpc: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    reach: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frequency: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    leads: Mapped[int | None] = mapped_column(Integer, nullable=True)
    link_clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    landing_page_views: Mapped[int | None] = mapped_column(Integer, nullable=True)
    purchases: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actions_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FacebookSyncCursor(Base):
    """Курсоры инкрементальной синхронизации по ad account."""

    __tablename__ = "facebook_sync_cursors"
    __table_args__ = (
        UniqueConstraint("ad_account_id", "cursor_key", name="uq_facebook_cursor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ad_account_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    cursor_key: Mapped[str] = mapped_column(String(64), nullable=False)
    last_synced_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
