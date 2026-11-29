"""Хеширование паролей и токены доступа.

Argon2id требует ресурсов CPU, поэтому хеширование и проверка выполняются
в потоке исполнителя: на цикле событий они блокировали бы остальные запросы
на все время работы.
"""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from starlette.concurrency import run_in_threadpool

from app.core.config import settings

_hasher = PasswordHasher()

# Проверка на реальном хеше делает неудачный вход таким же медленным, как
# успешный, чтобы время ответа не выдавало существование email.
DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(32))


async def hash_password(password: str) -> str:
    return await run_in_threadpool(_hasher.hash, password)


async def verify_password(password_hash: str, password: str) -> bool:
    try:
        return await run_in_threadpool(_hasher.verify, password_hash, password)
    except (Argon2Error, InvalidHashError):
        return False


def create_access_token(user_id: UUID, role: str) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_access_ttl_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Выбрасывает `jwt.InvalidTokenError` для некорректных, истекших или поддельных токенов."""
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
