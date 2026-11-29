"""Тесты работают с настоящей базой PostgreSQL, а не SQLite.

`DATABASE_URL` указывает на базу магазина; набор тестов выводит из неё `<name>_test`
и создаёт такую базу, если её нет. in-memory-режима намеренно нет: JSONB,
частичные индексы и `FOR UPDATE` есть только в Postgres, и тест, который их не
проверяет, мало чего доказывает.

Запуск через `make test` (внутри контейнера api) или задайте DATABASE_URL сами:

    DATABASE_URL=postgresql+asyncpg://cfa:cfa@localhost:5432/cfa uv run pytest
"""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.security import hash_password
from app.db.models import Base
from app.db.session import get_session
from app.domains.auth.models import User, UserRole
from app.main import app


def _find_contracts_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contracts"
        if candidate.is_dir():
            return candidate
    raise RuntimeError("contracts/ directory not found next to the service")


CONTRACTS_DIR = _find_contracts_dir()


def test_database_url() -> URL:
    url = make_url(settings.database_url)
    return url.set(database=f"{url.database}_test")


async def _create_database_if_missing(url: URL) -> None:
    admin = create_async_engine(
        url.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        async with admin.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": url.database},
            )
            if not exists:
                await conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        await admin.dispose()


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    url = test_database_url()
    await _create_database_if_missing(url)

    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def client(session_factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncClient]:
    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client
    app.dependency_overrides.clear()


async def _create_user(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    email: str,
    password: str,
    role: UserRole,
) -> None:
    async with session_factory() as session:
        session.add(User(email=email, password_hash=await hash_password(password), role=role))
        await session.commit()


async def _login(client: AsyncClient, *, email: str, password: str) -> str:
    response = await client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return str(response.json()["access_token"])


@pytest_asyncio.fixture
async def user_token(client: AsyncClient) -> str:
    email, password = "customer@example.com", "correct-horse"
    response = await client.post("/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    return await _login(client, email=email, password=password)


@pytest_asyncio.fixture
async def admin_token(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> str:
    email, password = "admin@example.com", "admin-password"
    await _create_user(session_factory, email=email, password=password, role=UserRole.admin)
    return await _login(client, email=email, password=password)


@pytest_asyncio.fixture
async def product(client: AsyncClient, admin_token: str) -> dict[str, Any]:
    response = await client.post(
        "/products",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "slug": "espresso-cup",
            "name": "Espresso cup",
            "category": "ceramics",
            "price_minor": 1299,
            "stock": 10,
        },
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def load_contract(name: str) -> dict[str, Any]:
    return json.loads((CONTRACTS_DIR / "events" / name).read_text(encoding="utf-8"))
