"""ORM: данные X Ads."""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class XadsCampaign(Base):
    """Справочник кампаний."""

    __tablename__ = "xads_campaigns"
    __table_args__ = (
        UniqueConstraint("id", "account_id", name="uq_xads_campaign"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    entity_status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    objective: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class XadsLineItem(Base):
    """Справочник line items (аналог ad groups)."""

    __tablename__ = "xads_line_items"
    __table_args__ = (
        UniqueConstraint("id", "account_id", name="uq_xads_line_item"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    entity_status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    objective: Mapped[str | None] = mapped_column(String(64), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class XadsPromotedTweet(Base):
    """Справочник promoted tweets (аналог ads)."""

    __tablename__ = "xads_promoted_tweets"
    __table_args__ = (
        UniqueConstraint("id", "account_id", name="uq_xads_promoted_tweet"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    line_item_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    tweet_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class XadsAdStatsDaily(Base):
    """Дневная статистика по promoted tweet."""

    __tablename__ = "xads_ad_stats_daily"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "report_date",
            "promoted_tweet_id",
            name="uq_xads_ad_stats_daily",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    promoted_tweet_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    line_item_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    campaign_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    placement: Mapped[str] = mapped_column(String(32), nullable=False, default="ALL_ON_TWITTER")
    impressions: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    clicks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    engagements: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    likes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    retweets: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    replies: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    follows: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    url_clicks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    billed_engagements: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    spend_micros: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class XadsSyncCursor(Base):
    """Курсор инкрементальной синхронизации."""

    __tablename__ = "xads_sync_cursors"
    __table_args__ = (
        UniqueConstraint("account_id", "cursor_key", name="uq_xads_cursor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    cursor_key: Mapped[str] = mapped_column(String(64), nullable=False)
    last_synced_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_modified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
