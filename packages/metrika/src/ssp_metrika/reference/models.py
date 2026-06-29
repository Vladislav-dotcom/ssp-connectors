"""ORM: агрегаты Яндекс.Метрики."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class MetrikaDailyTotal(Base):
    """KPI по дням (bytime без dimensions)."""

    __tablename__ = "metrika_daily_totals"
    __table_args__ = (
        UniqueConstraint("counter_id", "report_date", name="uq_metrika_daily_counter_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    counter_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    visits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    users: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bounce_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    page_depth: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    avg_visit_duration_seconds: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4), nullable=True
    )
    sampled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sample_share: Mapped[Decimal | None] = mapped_column(Numeric(8, 6), nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MetrikaReportRow(Base):
    """Строка dimension-отчёта за день."""

    __tablename__ = "metrika_report_rows"
    __table_args__ = (
        UniqueConstraint(
            "counter_id",
            "report_key",
            "report_date",
            "dimension_key",
            name="uq_metrika_report_row_natural",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    counter_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    report_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    dimension_key: Mapped[str] = mapped_column(String(32), nullable=False)
    dimension_values: Mapped[dict] = mapped_column(JSON, nullable=False)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MetrikaSyncCursor(Base):
    """Курсор инкрементальной синхронизации."""

    __tablename__ = "metrika_sync_cursors"
    __table_args__ = (
        UniqueConstraint("counter_id", "report_key", name="uq_metrika_cursor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    counter_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    report_key: Mapped[str] = mapped_column(String(64), nullable=False)
    last_synced_date: Mapped[date] = mapped_column(Date, nullable=False)


class MetrikaGoal(Base):
    """Кэш целей Management API."""

    __tablename__ = "metrika_goals"
    __table_args__ = (
        UniqueConstraint("counter_id", "goal_id", name="uq_metrika_goal"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    counter_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    goal_id: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    goal_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
