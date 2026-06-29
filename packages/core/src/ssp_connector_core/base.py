from abc import ABC, abstractmethod
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession


class BaseConnector(ABC):
    """Базовый класс для всех ETL-коннекторов.

    Паттерн: fetch() → parse() → load()
    """

    def __init__(self, settings: Any | None = None) -> None:
        self.settings = settings

    @abstractmethod
    async def fetch(self) -> list[Any]:
        """Получает сырые данные из источника."""

    @abstractmethod
    def parse(self, raw_data: list[Any]) -> list[Any]:
        """Преобразует сырые данные в ORM-объекты."""

    @abstractmethod
    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        """Сохраняет записи в БД идемпотентно."""
