"""SQLAlchemy base and optional session factory (configure in host app)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

_session_factory: async_sessionmaker[AsyncSession] | None = None


class Base(DeclarativeBase):
    """Базовый класс для ORM-моделей reference-коннекторов."""


def configure_session_factory(database_url: str, *, echo: bool = False) -> None:
    """Вызывается из host-приложения перед запуском reference connector."""
    global _session_factory
    engine = create_async_engine(
        database_url,
        echo=echo,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=10,
    )
    _session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        raise RuntimeError(
            "Session factory not configured. "
            "Call ssp_connector_core.db.configure_session_factory(DATABASE_URL) first."
        )
    return _session_factory


# Alias for connectors that used app.db.base.async_session_factory
async_session_factory: Callable[[], Any] | None = None


def bind_async_session_factory() -> None:
    """Sync module-level alias used by reference connectors after configure."""
    global async_session_factory
    async_session_factory = get_session_factory()
