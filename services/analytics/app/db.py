"""Асинхронный движок и создание схемы аналитики."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)

from app.config import settings
from app.models import Base

engine: AsyncEngine = create_async_engine(
    settings.analytics_database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=5,
)

SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def ensure_schema() -> None:
    """Создать таблицы аналитики, если их нет.

    `create_all` идемпотентен и сначала проверяет схему, поэтому перезапуск
    воркера безопасен. Он добавляет отсутствующие таблицы, но не столбцы:
    у аналитики нет инструмента миграций — описанный компромисс 4-го этапа.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
