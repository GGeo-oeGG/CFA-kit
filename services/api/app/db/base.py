from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Детерминированные имена ограничений. Без этого автогенерируемые миграции
# называют ограничения как попало, и позже `alembic downgrade` не может
# надежно их удалить.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Декларативная база для всех таблиц, принадлежащих сервису API."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
