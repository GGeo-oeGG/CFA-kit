"""Схемы сообщений, которые проверяет воркер аналитики.

Конверт повторяет `contracts/README.md`; модели payload повторяют файлы JSON
Schema в `contracts/events/`. Дублирование намеренное: этот сервис не импортирует
API, и изменение контракта должно ломать тест здесь.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

ORDER_PAID = "order.paid"
ORDER_CREATED = "order.created"
PRODUCT_VIEWED = "product.viewed"
CART_ITEM_ADDED = "cart.item_added"
USER_REGISTERED = "user.registered"


class IncomingEvent(BaseModel):
    # Неизвестные поля игнорируются: контракт допускает аддитивные изменения
    # в рамках schema_version, и старый потребитель должен продолжать работать.
    event_id: UUID
    event_type: str = Field(min_length=1, max_length=100)
    schema_version: int = Field(ge=1)
    occurred_at: datetime
    producer: str
    payload: dict[str, Any]


class OrderPaidItem(BaseModel):
    product_id: UUID
    category: str = Field(min_length=1, max_length=80)
    quantity: int = Field(ge=1)
    unit_price_minor: int = Field(ge=0)


class OrderPaidPayload(BaseModel):
    order_id: UUID
    user_id: UUID
    amount_minor: int = Field(ge=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    items: list[OrderPaidItem] = Field(min_length=1)


class OrderCreatedPayload(BaseModel):
    """Шаг 3 воронки. Та же структура, что у `order.paid`, без факта оплаты."""

    order_id: UUID
    user_id: UUID
    amount_minor: int = Field(ge=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    items: list[OrderPaidItem] = Field(min_length=1)
    session_id: UUID | None = None


class ProductViewedPayload(BaseModel):
    user_id: UUID
    product_id: UUID
    slug: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=80)
    # Необязательно и сейчас равно `user_id`; анонимные сессии появятся позже.
    session_id: UUID | None = None


class CartItemAddedPayload(BaseModel):
    user_id: UUID
    product_id: UUID
    quantity: int = Field(ge=1)
    unit_price_minor: int = Field(ge=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    session_id: UUID | None = None


class UserRegisteredPayload(BaseModel):
    user_id: UUID
    session_id: UUID | None = None


# Известные типы проверяются, даже если ничто не проецируется: payload,
# отклонившийся от контракта, должен уйти в DLQ, а не сохраниться как корректный.
# Типы, отсутствующие в этой карте, попадают в сырой лог и игнорируются.
PAYLOAD_MODELS: dict[str, type[BaseModel]] = {
    ORDER_PAID: OrderPaidPayload,
    ORDER_CREATED: OrderCreatedPayload,
    PRODUCT_VIEWED: ProductViewedPayload,
    CART_ITEM_ADDED: CartItemAddedPayload,
    USER_REGISTERED: UserRegisteredPayload,
}
