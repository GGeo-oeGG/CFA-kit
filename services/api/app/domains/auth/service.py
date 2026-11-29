from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict
from app.core.security import DUMMY_HASH, hash_password, verify_password
from app.domains.auth.events import user_registered_payload
from app.domains.auth.models import User, UserRole
from app.events.outbox import enqueue


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def register(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    occurred_at: datetime | None = None,
) -> User:
    normalized = normalize_email(email)
    exists = await session.scalar(select(User.id).where(User.email == normalized))
    if exists is not None:
        raise Conflict("email is already registered")

    user = User(
        email=normalized,
        password_hash=await hash_password(password),
        role=UserRole.customer,
    )
    if occurred_at is not None:
        user.created_at = occurred_at
    session.add(user)
    await session.flush()
    # Когортам регистрации это событие нужно с первого дня; оно пишется
    # в той же транзакции, что и строка пользователя.
    enqueue(
        session,
        "user.registered",
        user_registered_payload(user),
        occurred_at=occurred_at,
    )
    await session.commit()
    return user


async def authenticate(session: AsyncSession, *, email: str, password: str) -> User | None:
    """Возвращает пользователя при верных учётных данных, иначе `None`.

    Проверка пароля выполняется всегда, поэтому неверный email и неверный
    пароль занимают одинаковое время.
    """
    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None:
        await verify_password(DUMMY_HASH, password)
        return None
    if not await verify_password(user.password_hash, password):
        return None
    return user


async def count_users(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(User)) or 0
