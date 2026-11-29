"""Оформление заказа и оплата.

`checkout` переносит корзину в неизменяемый снимок заказа и резервирует
остатки под блокировками строк. `pay` идемпотентен в том смысле, что повторная
оплата даёт 409, а не второе списание: строка outbox пишется ровно один раз
в той же транзакции, что и смена статуса.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.domains.auth.models import User, UserRole
from app.domains.cart import service as cart_service
from app.domains.catalog import service as catalog
from app.domains.orders.events import order_created_payload, order_paid_payload
from app.domains.orders.models import Order, OrderItem, OrderStatus
from app.events.outbox import enqueue


async def checkout(
    session: AsyncSession, user_id: UUID, *, occurred_at: datetime | None = None
) -> Order:
    cart_lines = await cart_service.get_checkout_lines(session, user_id)
    if not cart_lines:
        raise Conflict("cart is empty")

    quantities = {line.product_id: line.quantity for line in cart_lines}
    lines = await catalog.reserve_stock(session, quantities)

    order = Order(
        user_id=user_id,
        status=OrderStatus.pending,
        total_minor=sum(line.unit_price_minor * line.quantity for line in lines),
        currency=lines[0].currency,
    )
    if occurred_at is not None:
        # Бэкфилл передаёт реальное время; серверное значение остаётся для HTTP.
        order.created_at = occurred_at
    # Коллекция создаётся пустой и загруженной: после flush ниже заказ уже
    # сохранён, а обращение к незагруженной связи в асинхронном коде выбросит
    # MissingGreenlet вместо выполнения IO.
    order.items = []
    session.add(order)
    await session.flush()

    for line in lines:
        # Добавляем через связь, чтобы `order_created_payload` читал тот же
        # снимок, который позже опубликует `order.paid`.
        order.items.append(
            OrderItem(
                order_id=order.id,
                product_id=line.product_id,
                product_name=line.name,
                category=line.category,
                quantity=line.quantity,
                unit_price_minor=line.unit_price_minor,
            )
        )

    # Шаг 3 воронки. Остатки уже зарезервированы выше, поэтому событие
    # записывается только для оформления, которое действительно закоммитится.
    enqueue(
        session,
        "order.created",
        order_created_payload(order),
        occurred_at=occurred_at,
    )

    await cart_service.clear(session, user_id)
    await session.commit()
    await session.refresh(order, attribute_names=["items"])
    return order


async def pay(
    session: AsyncSession,
    user: User,
    order_id: UUID,
    *,
    occurred_at: datetime | None = None,
) -> Order:
    order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None or (order.user_id != user.id and user.role is not UserRole.admin):
        # Одинаковый ответ для "не существует" и "принадлежит другому":
        # идентификаторы заказов не должны перебираться.
        raise NotFound("order not found")
    if order.status is not OrderStatus.pending:
        raise Conflict(f"order is {order.status.value}")

    order.status = OrderStatus.paid
    order.paid_at = occurred_at or datetime.now(UTC)
    enqueue(session, "order.paid", order_paid_payload(order), occurred_at=occurred_at)
    await session.commit()
    await session.refresh(order, attribute_names=["items"])
    return order


async def get_order(session: AsyncSession, user: User, order_id: UUID) -> Order:
    order = await session.scalar(select(Order).where(Order.id == order_id))
    if order is None or (order.user_id != user.id and user.role is not UserRole.admin):
        raise NotFound("order not found")
    return order


async def list_orders(session: AsyncSession, user: User) -> list[Order]:
    stmt = select(Order).order_by(Order.created_at.desc())
    if user.role is not UserRole.admin:
        stmt = stmt.where(Order.user_id == user.id)
    return list((await session.scalars(stmt)).all())
