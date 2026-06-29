from sqlalchemy import JSON, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ssp_connector_core.db import Base


class Article(Base):
    """Статья движения денег / P&L (категория операции).

    Иерархическая — статья может входить в группу (parent_id).
    Пример: "Выручка от продаж" → группа "Доходы операционные"
    """

    __tablename__ = "articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    code: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)

    # Тип отчёта: oddc (ОДДС) | opiu (ОПИУ) | both
    report_type: Mapped[str] = mapped_column(String(16), nullable=False, default="both")

    # Finolog activities: operating | investing | financing
    activities: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)

    # Направление: income (поступление) | expense (выбытие)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)

    # Иерархия
    parent_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("articles.id"), nullable=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Внешний ID из источника (Finolog, Google Sheets)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)

    children: Mapped[list["Article"]] = relationship(
        "Article", back_populates="parent", foreign_keys=[parent_id]
    )
    parent: Mapped["Article | None"] = relationship(
        "Article", back_populates="children", remote_side=[id]
    )

    __table_args__ = (
        Index(
            "ix_articles_source_external",
            "source",
            "external_id",
            unique=True,
            postgresql_where="external_id IS NOT NULL",
        ),
    )


from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class Plan(Base):
    """Плановое значение по статье на период.

    Загружается из Google Sheets. Используется на странице ПЛАН/ФАКТ.
    """

    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Период: первый день месяца (2026-05-01 = май 2026)
    period_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    article_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("articles.id"), nullable=False, index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)

    entity_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="google_sheets", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        # Уникальность: один план на статью/период/юрлицо
        Index("ix_plans_period_article_entity", "period_date", "article_id", "entity_id", unique=True),
    )


from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class PlanByName(Base):
    """Плановое значение по имени строки ПЛАН/ФАКТ (без Article в Finolog)."""

    __tablename__ = "plan_by_name"

    id: Mapped[int] = mapped_column(primary_key=True)

    article_name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    period_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)

    entity_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    source: Mapped[str] = mapped_column(String(128), default="google_sheets", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        Index(
            "ix_plan_by_name_period_name_entity",
            "period_date",
            "article_name",
            "entity_id",
            unique=True,
        ),
    )


from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, Date, DateTime, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class RoyaltyPayment(Base):
    """Строка листа «Роялти» из Google Sheets."""

    __tablename__ = "royalty_payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    external_key: Mapped[str] = mapped_column(String(64), nullable=False)

    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    month_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    operation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    revenue: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    launch_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    royalty_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    amount_with_vat: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    bank_commission: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    paid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    debt: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    act: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    debt_agreed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    disabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    partner: Mapped[str] = mapped_column(String(256), nullable=False)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    legal_entity: Mapped[str | None] = mapped_column(String(256), nullable=True)
    contract_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    percent_text: Mapped[str | None] = mapped_column(String(64), nullable=True)
    min_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    segment: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sequence_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    edi: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_royalty_payments_source_key", "source", "external_key", unique=True),
    )


from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, Date, DateTime, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class SubscriptionRf(Base):
    """Строка листа «Подписки РФ» из Google Sheets."""

    __tablename__ = "subscriptions_rf"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    external_key: Mapped[str] = mapped_column(String(64), nullable=False)

    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    month_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    deadline_raw: Mapped[str | None] = mapped_column(String(64), nullable=True)
    deadline_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    partner: Mapped[str] = mapped_column(String(256), nullable=False)
    subscription_contract_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2), nullable=True
    )
    amount_with_vat: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    payment_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    period_months_text: Mapped[str | None] = mapped_column(String(64), nullable=True)
    paid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    debt: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    disabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    comment: Mapped[str | None] = mapped_column(String(512), nullable=True)
    comment2: Mapped[str | None] = mapped_column(String(512), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_subscriptions_rf_source_key", "source", "external_key", unique=True),
    )


from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class SheetCorrection(Base):
    """Корректировка из Google Sheets (формат period | article_code | amount | comment)."""

    __tablename__ = "sheet_corrections"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    external_key: Mapped[str] = mapped_column(String(64), nullable=False)
    period_date: Mapped[date] = mapped_column(Date, nullable=False)
    article_code: Mapped[str] = mapped_column(String(64), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    comment: Mapped[str | None] = mapped_column(String(512), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_sheet_corrections_source_key", "source", "external_key", unique=True),
    )


from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class PlanFactStructure(Base):
    """Иерархия строк отчёта ПЛАН/ФАКТ из Google Sheets.

    Загружается с листа «Структура план/факт». fact_source задаёт,
    откуда брать факт на этапе расчёта (orders, royalty, article, structure).
    """

    __tablename__ = "plan_fact_structure"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False, index=True)

    group_name: Mapped[str] = mapped_column(String(256), nullable=False)
    group_sort: Mapped[int] = mapped_column(Integer, nullable=False)
    subgroup_name: Mapped[str] = mapped_column(String(256), nullable=False)
    subgroup_sort: Mapped[int] = mapped_column(Integer, nullable=False)
    article_name: Mapped[str] = mapped_column(String(256), nullable=False)
    article_sort: Mapped[int] = mapped_column(Integer, nullable=False)

    fact_source: Mapped[str] = mapped_column(String(32), nullable=False)
    article_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("articles.id"), nullable=True, index=True
    )
    is_calculated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        Index(
            "ix_plan_fact_structure_source_sort",
            "source",
            "article_sort",
            unique=True,
        ),
    )


"""Ежедневные метрики менеджеров продаж из Google Sheets."""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class SalesManagerDaily(Base):
    """Плоская строка: менеджер × метрика × день (план/факт)."""

    __tablename__ = "sales_manager_daily"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False)
    manager_name: Mapped[str] = mapped_column(String(256), nullable=False)
    group_code: Mapped[str] = mapped_column(String(16), nullable=False)
    subgroup_code: Mapped[str] = mapped_column(String(16), nullable=False)
    metric_code: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_label: Mapped[str | None] = mapped_column(String(512), nullable=True)
    plan: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    fact: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    source_sheet: Mapped[str] = mapped_column(String(128), nullable=False)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        Index(
            "ix_sales_manager_daily_natural_key",
            "report_date",
            "manager_name",
            "group_code",
            "subgroup_code",
            "metric_code",
            unique=True,
        ),
        Index(
            "ix_sales_manager_daily_group_date",
            "group_code",
            "subgroup_code",
            "report_date",
        ),
        Index(
            "ix_sales_manager_daily_manager_date",
            "manager_name",
            "report_date",
        ),
    )
