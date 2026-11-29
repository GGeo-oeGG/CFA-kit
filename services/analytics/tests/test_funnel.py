"""Запрос `queries/funnel.sql` на настоящей базе: формы и проценты.

Запрос читает сырой лог `events`, поэтому тесты вставляют события напрямую,
минуя процессор. Важно, что первая вкладка панели получает ожидаемые четыре строки
и честные проценты, включая пустой случай.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Event

FUNNEL_SQL = Path(__file__).resolve().parents[1] / "queries" / "funnel.sql"
SINCE = datetime(1970, 1, 1, tzinfo=UTC)


def _event(event_type: str, user_id: Any, *, occurred_at: datetime | None = None) -> Event:
    return Event(
        event_id=uuid4(),
        event_type=event_type,
        schema_version=1,
        occurred_at=occurred_at or datetime.now(UTC),
        producer="api",
        payload={"user_id": str(user_id)},
    )


async def _run(
    session_factory: async_sessionmaker[AsyncSession],
) -> list[dict[str, Any]]:
    async with session_factory() as session:
        result = await session.execute(
            text(FUNNEL_SQL.read_text(encoding="utf-8")), {"since": SINCE}
        )
        return [dict(row) for row in result.mappings().all()]


async def test_funnel_counts_users_per_step_and_their_conversion(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    viewer, buyer = uuid4(), uuid4()
    async with session_factory() as session:
        session.add_all(
            [
                # Два пользователя просматривали; дальше пошёл только один.
                _event("product.viewed", viewer),
                _event("product.viewed", buyer),
                _event("cart.item_added", buyer),
                _event("order.created", buyer),
                _event("order.paid", buyer),
                # Не шаг воронки: не должен менять счётчики.
                _event("user.registered", viewer),
            ]
        )
        await session.commit()

    rows = await _run(session_factory)

    assert [row["step"] for row in rows] == [1, 2, 3, 4]
    assert [row["event_type"] for row in rows] == [
        "product.viewed",
        "cart.item_added",
        "order.created",
        "order.paid",
    ]
    assert [row["users"] for row in rows] == [2, 1, 1, 1]
    # Шаг 1 по определению — верх воронки.
    assert rows[0]["share_of_views_pct"] == 100.0
    assert [row["share_of_views_pct"] for row in rows[1:]] == [50.0, 50.0, 50.0]
    # У шага 1 нет предыдущего, поэтому нечего конвертировать.
    assert rows[0]["step_conversion_pct"] is None
    assert [row["step_conversion_pct"] for row in rows[1:]] == [50.0, 100.0, 100.0]


async def test_funnel_steps_are_independent(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # Пользователь, добавивший в корзину без просмотра в интервале, всё равно
    # считается на шаге 2: воронка неупорядоченная, а не строгая последовательность.
    async with session_factory() as session:
        session.add(_event("cart.item_added", uuid4()))
        await session.commit()

    rows = await _run(session_factory)

    assert [row["users"] for row in rows] == [0, 1, 0, 0]
    # Просмотров нет, значит, нет знаменателя для доли.
    assert rows[0]["share_of_views_pct"] is None
    assert rows[1]["share_of_views_pct"] is None
    assert rows[1]["step_conversion_pct"] is None


async def test_funnel_with_no_events_still_returns_four_zero_rows(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    rows = await _run(session_factory)

    assert len(rows) == 4
    assert [row["users"] for row in rows] == [0, 0, 0, 0]
