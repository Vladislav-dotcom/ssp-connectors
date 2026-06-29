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


class Transaction(Base):
    """Финансовая операция (факт из Finolog или другого источника).

    Нормализованная таблица — все источники приводятся к единой схеме.
    raw_json хранит оригинальные данные для отладки и перепарсинга.
    """

    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Ключевые поля
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)

    # Классификация
    article_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("articles.id"), nullable=True, index=True
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)  # income | expense
    report_type: Mapped[str] = mapped_column(String(16), nullable=False, default="oddc")

    # Мультиюрлицо (на вырост, сейчас всегда "default")
    entity_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False)

    # Источник
    source: Mapped[str] = mapped_column(String(64), nullable=False)  # finolog | manual
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # Мета
    comment: Mapped[str | None] = mapped_column(String(512), nullable=True)
    contractor: Mapped[str | None] = mapped_column(String(256), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        # Уникальность по внешнему ID + источнику (для idempotent upsert)
        Index("ix_transactions_source_external", "source", "external_id", unique=True,
              postgresql_where="external_id IS NOT NULL"),
        # Ускорение выборок по периоду
        Index("ix_transactions_date_article", "date", "article_id"),
    )


from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class Order(Base):
    """Заказ Finolog (выручка по отгрузкам для ОПИУ)."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    shipment_usd: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    category_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    finolog_category_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        Index(
            "ix_orders_source_external",
            "source",
            "external_id",
            unique=True,
        ),
    )


"""Счета Finolog (балансы для ФинПульс)."""

from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ssp_connector_core.db import Base


class FinologAccount(Base):
    """Счёт Finolog с последним синхронизированным балансом."""

    __tablename__ = "finolog_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    balance_native: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    balance_usd: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    raw_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
