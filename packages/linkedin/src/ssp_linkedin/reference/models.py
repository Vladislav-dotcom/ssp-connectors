"""ORM: данные LinkedIn Ads (Marketing API)."""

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


class LinkedInAdAccount(Base):
    """Рекламный аккаунт после discovery."""

    __tablename__ = "linkedin_ad_accounts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    account_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    reference_org_urn: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LinkedInCampaignGroup(Base):
    """Справочник групп кампаний."""

    __tablename__ = "linkedin_campaign_groups"
    __table_args__ = (
        UniqueConstraint("id", "account_id", name="uq_linkedin_campaign_group"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LinkedInCampaign(Base):
    """Справочник кампаний."""

    __tablename__ = "linkedin_campaigns"
    __table_args__ = (
        UniqueConstraint("id", "account_id", name="uq_linkedin_campaign"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, index=True)
    campaign_group_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    campaign_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    objective: Mapped[str | None] = mapped_column(String(64), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LinkedInCreative(Base):
    """Справочник креативов."""

    __tablename__ = "linkedin_creatives"
    __table_args__ = (
        UniqueConstraint("id", "account_id", name="uq_linkedin_creative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, index=True)
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    creative_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LinkedInCreativeStatsDaily(Base):
    """Дневная статистика по креативам (adAnalytics CREATIVE × DAILY)."""

    __tablename__ = "linkedin_creative_stats_daily"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "report_date",
            "creative_id",
            name="uq_linkedin_creative_stats_daily",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    creative_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    impressions: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    clicks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    cost_local: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    landing_page_clicks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    external_website_conversions: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    external_website_post_click_conversions: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    external_website_post_view_conversions: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    one_click_leads: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    one_click_lead_form_opens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    video_views: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    video_starts: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_engagements: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    follows: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    likes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shares: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    company_page_clicks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LinkedInSyncCursor(Base):
    """Курсоры инкрементальной синхронизации."""

    __tablename__ = "linkedin_sync_cursors"
    __table_args__ = (
        UniqueConstraint("account_id", "cursor_key", name="uq_linkedin_sync_cursor"),
    )

    account_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cursor_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_synced_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
