"""Полезная нагрузка событий домена, публикуемых этим сервисом.

id строки outbox становится `event_id`, когда его публикует relay; в колонке
`outbox.payload` лежит только полезная нагрузка. См. contracts/events/*.json.
"""

from typing import Any

from app.domains.orders.models import Order


def _items_payload(order: Order) -> list[dict[str, Any]]:
    return [
        {
            "product_id": str(item.product_id),
            "category": item.category,
            "quantity": item.quantity,
            "unit_price_minor": item.unit_price_minor,
        }
        for item in order.items
    ]


def order_created_payload(order: Order) -> dict[str, Any]:
    """Шаг 3 воронки: остатки зарезервированы, заказ создан, но не оплачен."""
    return {
        "order_id": str(order.id),
        "user_id": str(order.user_id),
        "amount_minor": order.total_minor,
        "currency": order.currency,
        "items": _items_payload(order),
        # Равно user_id, пока не появятся анонимные сессии.
        "session_id": str(order.user_id),
    }


def order_paid_payload(order: Order) -> dict[str, Any]:
    return {
        "order_id": str(order.id),
        "user_id": str(order.user_id),
        "amount_minor": order.total_minor,
        "currency": order.currency,
        "items": _items_payload(order),
    }
