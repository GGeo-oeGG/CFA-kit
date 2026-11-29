"""Импортируйте здесь все модели, чтобы Alembic autogenerate видел полные метаданные.

Никогда не импортируйте этот модуль из обработчиков запросов: он предназначен
для окружения миграций (и для фикстур тестов, создающих схему).
"""

from app.db.base import Base
from app.domains.auth.models import User
from app.domains.cart.models import Cart, CartItem
from app.domains.catalog.models import Product
from app.domains.orders.models import Order, OrderItem
from app.events.models import OutboxEvent

__all__ = [
    "Base",
    "Cart",
    "CartItem",
    "Order",
    "OrderItem",
    "OutboxEvent",
    "Product",
    "User",
]
