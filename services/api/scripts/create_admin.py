"""Создать пользователя или повысить его до администратора.

Публичного эндпоинта "стать админом" намеренно нет: повышение должно происходить
с доступом к оболочке развёрнутого сервиса, а не по HTTP.

    docker compose run --rm api python -m scripts.create_admin --email ops@example.com
    docker compose run --rm api python -m scripts.create_admin --email ops@example.com --password ...

Без `--password` пароль берётся из `ADMIN_PASSWORD` или запрашивается с клавиатуры.
"""

import argparse
import asyncio
import getpass
import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.db.session import SessionFactory
from app.domains.auth.models import User, UserRole


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", default=None)
    return parser.parse_args()


def read_password(given: str | None) -> str:
    password = given or os.getenv("ADMIN_PASSWORD") or getpass.getpass("Password: ")
    if len(password) < 8:
        raise SystemExit("password must be at least 8 characters")
    return password


async def promote_or_create(session: AsyncSession, email: str, password: str) -> str:
    normalized = email.strip().lower()
    user = await session.scalar(select(User).where(User.email == normalized))
    if user is None:
        session.add(
            User(
                email=normalized,
                password_hash=await hash_password(password),
                role=UserRole.admin,
            )
        )
        await session.commit()
        return f"created admin {normalized}"
    if user.role is UserRole.admin:
        return f"{normalized} is already an admin"
    user.role = UserRole.admin
    await session.commit()
    return f"promoted {normalized} to admin"


async def main() -> None:
    args = parse_args()
    async with SessionFactory() as session:
        print(await promote_or_create(session, args.email, read_password(args.password)))


if __name__ == "__main__":
    asyncio.run(main())
