"""Общие зависимости FastAPI: текущий пользователь и проверки ролей."""

from uuid import UUID

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, Unauthorized
from app.core.security import decode_access_token
from app.db.session import get_session
from app.domains.auth.models import User, UserRole

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
) -> User:
    if credentials is None:
        raise Unauthorized("authentication required")
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = UUID(str(claims["sub"]))
    except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
        raise Unauthorized("invalid or expired token") from exc

    # Роль перечитывается из базы, а не берется из токена: пониженный в правах
    # администратор сохраняет старый токен до истечения срока, но теряет доступ.
    user = await session.get(User, user_id)
    if user is None:
        raise Unauthorized("user no longer exists")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role is not UserRole.admin:
        raise Forbidden("admin role required")
    return user


async def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
) -> User | None:
    """Вызывающий, если прислан корректный токен, иначе `None`.

    Используется публичными эндпоинтами, которым нужно знать, кто просматривает
    каталог. Отсутствие или некорректность токена означает «аноним», но не 401:
    устаревший токен во вкладке браузера не должен ломать каталог.
    """
    if credentials is None:
        return None
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = UUID(str(claims["sub"]))
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None
    return await session.get(User, user_id)
