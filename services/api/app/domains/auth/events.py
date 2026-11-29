"""События аутентификации. `user.registered` открывает когорту регистрации."""

from typing import Any

from app.domains.auth.models import User


def user_registered_payload(user: User) -> dict[str, Any]:
    """Без email: когорте нужен только идентификатор, PII остаётся в БД магазина."""
    return {
        "user_id": str(user.id),
        # Равно user_id, пока не появятся анонимные сессии.
        "session_id": str(user.id),
    }
