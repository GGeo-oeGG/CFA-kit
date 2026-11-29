"""Запись проекций и проигрывание лога.

Проекция — upsert по бизнес-идентификатору, не добавление строк: повторное
проигрывание лога должно сходиться к тем же числам. Всё внутри транзакции
вызывающего, поэтому проекция и метка дедупликации фиксируются вместе.
"""

import logging
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Event, OrderFact, OrderItemFact
from app.schemas import (
    PAYLOAD_MODELS,
    IncomingEvent,
    OrderPaidPayload,
)

log = logging.getLogger("analytics.projections")


class MalformedPayload(ValueError):
    """Конверт корректен, но payload не соответствует контракту."""


def parse_payload(event: IncomingEvent) -> BaseModel | None:
    """Проверить известный payload; `None` означает, что воркер не знает этот тип.

    Проверка отделена от проекции: у события воронки пока нет таблицы проекции,
    но некорректный payload всё равно должен быть отклонён, а не сохранён как
    корректный.
    """
    model = PAYLOAD_MODELS.get(event.event_type)
    if model is None:
        return None
    try:
        return model.model_validate(event.payload)
    except ValidationError as exc:
        raise MalformedPayload(str(exc)) from exc


async def apply_order_paid(
    session: AsyncSession, event: IncomingEvent, payload: OrderPaidPayload
) -> None:
    """Записать факт заказа и заменить его строки.

    `amount_minor` — авторитетная сумма из события; выручка по строкам —
    `quantity * unit_price_minor`, может отличаться при скидке на весь заказ.
    Хранение обоих значений позволяет запросу указать, какое из них имеется в виду.
    """
    lines = [
        {
            "order_id": payload.order_id,
            "product_id": item.product_id,
            "category": item.category,
            "quantity": item.quantity,
            "unit_price_minor": item.unit_price_minor,
            "revenue_minor": item.quantity * item.unit_price_minor,
        }
        for item in payload.items
    ]

    statement = insert(OrderFact).values(
        order_id=payload.order_id,
        user_id=payload.user_id,
        paid_at=event.occurred_at,
        amount_minor=payload.amount_minor,
        currency=payload.currency,
        item_count=len(lines),
        unit_count=sum(item.quantity for item in payload.items),
        event_id=event.event_id,
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["order_id"],
            set_={
                "user_id": statement.excluded.user_id,
                "paid_at": statement.excluded.paid_at,
                "amount_minor": statement.excluded.amount_minor,
                "currency": statement.excluded.currency,
                "item_count": statement.excluded.item_count,
                "unit_count": statement.excluded.unit_count,
                "event_id": statement.excluded.event_id,
            },
        )
    )

    # Замена вместо upsert: потеря строки в payload означает потерю её в проекции.
    # В той же транзакции, поэтому читатель никогда не увидит половину заказа.
    await session.execute(delete(OrderItemFact).where(OrderItemFact.order_id == payload.order_id))
    await session.execute(insert(OrderItemFact), lines)


async def apply(session: AsyncSession, event: IncomingEvent) -> bool:
    """Проецировать одно событие. Возвращает False, если проецировать нечего.

    Известные payload проверяются сначала: некорректный payload воронки помечается
    `skipped`, а не игнорируется. Неизвестные типы идут в сырой лог и здесь
    игнорируются: так старый потребитель выживает, когда продюсер испускает
    новый факт.
    """
    payload = parse_payload(event)
    if isinstance(payload, OrderPaidPayload):
        await apply_order_paid(session, event, payload)
        return True
    return False


@dataclass(slots=True)
class RebuildStats:
    events: int = 0
    projected: int = 0
    ignored: int = 0
    skipped: int = 0


async def rebuild(session_factory: async_sessionmaker[AsyncSession]) -> RebuildStats:
    """Удалить проекции и проиграть сырой лог в порядке наступления фактов.

    Одна транзакция: сбой в середине проигрывания оставляет предыдущие проекции
    нетронутыми. Это масштаб демо (весь лог читается в память); настоящая
    перестройка читала бы батчами и писала в теневую таблицу.
    """
    stats = RebuildStats()
    async with session_factory() as session, session.begin():
        await session.execute(delete(OrderItemFact))
        await session.execute(delete(OrderFact))

        rows = await session.scalars(select(Event).order_by(Event.occurred_at, Event.event_id))
        for row in rows:
            stats.events += 1
            event = IncomingEvent(
                event_id=row.event_id,
                event_type=row.event_type,
                schema_version=row.schema_version,
                occurred_at=row.occurred_at,
                producer=row.producer,
                payload=row.payload,
            )
            try:
                projected = await apply(session, event)
            except MalformedPayload:
                # Плохая строка остаётся в логе; это не повод прерывать перестройку.
                log.warning(
                    "skipping malformed event during replay",
                    extra={"event_id": row.event_id},
                )
                stats.skipped += 1
                continue
            if projected:
                stats.projected += 1
            else:
                stats.ignored += 1

    log.info(
        "projections rebuilt",
        extra={
            "events": stats.events,
            "projected": stats.projected,
            "ignored": stats.ignored,
            "skipped": stats.skipped,
        },
    )
    return stats
