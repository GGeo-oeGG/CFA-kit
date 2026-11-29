"""Сборщики сообщений по контрактам, общие для тестовых модулей."""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4


def envelope(
    event_type: str,
    payload: dict[str, Any],
    *,
    event_id: UUID | None = None,
    occurred_at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "event_id": str(event_id or uuid4()),
        "event_type": event_type,
        "schema_version": 1,
        "occurred_at": (occurred_at or datetime.now(UTC)).isoformat(),
        "producer": "api",
        "payload": payload,
    }


def order_paid_envelope(
    *,
    event_id: UUID | None = None,
    order_id: UUID | None = None,
    user_id: UUID | None = None,
    amount_minor: int = 2598,
    occurred_at: datetime | None = None,
    items: list[dict[str, Any]] | None = None,
    product_id: UUID | None = None,
) -> dict[str, Any]:
    """Payload, соответствующий `contracts/events/order.paid.json`."""
    return envelope(
        "order.paid",
        {
            "order_id": str(order_id or uuid4()),
            "user_id": str(user_id or uuid4()),
            "amount_minor": amount_minor,
            "currency": "EUR",
            "items": items
            if items is not None
            else [
                {
                    "product_id": str(product_id or uuid4()),
                    "category": "ceramics",
                    "quantity": 2,
                    "unit_price_minor": amount_minor // 2,
                }
            ],
        },
        event_id=event_id,
        occurred_at=occurred_at,
    )


def product_viewed_envelope(
    *,
    user_id: UUID | None = None,
    product_id: UUID | None = None,
    occurred_at: datetime | None = None,
) -> dict[str, Any]:
    """Payload, соответствующий `contracts/events/product.viewed.json`."""
    session = user_id or uuid4()
    return envelope(
        "product.viewed",
        {
            "user_id": str(session),
            "product_id": str(product_id or uuid4()),
            "slug": "espresso-cup",
            "category": "ceramics",
            "session_id": str(session),
        },
        occurred_at=occurred_at,
    )


def cart_item_added_envelope(
    *,
    user_id: UUID | None = None,
    product_id: UUID | None = None,
    quantity: int = 1,
    occurred_at: datetime | None = None,
) -> dict[str, Any]:
    """Payload, соответствующий `contracts/events/cart.item_added.json`."""
    session = user_id or uuid4()
    return envelope(
        "cart.item_added",
        {
            "user_id": str(session),
            "product_id": str(product_id or uuid4()),
            "quantity": quantity,
            "unit_price_minor": 1299,
            "currency": "EUR",
            "session_id": str(session),
        },
        occurred_at=occurred_at,
    )


def order_created_envelope(
    *,
    user_id: UUID | None = None,
    order_id: UUID | None = None,
    amount_minor: int = 2598,
    occurred_at: datetime | None = None,
) -> dict[str, Any]:
    """Payload, соответствующий `contracts/events/order.created.json`."""
    session = user_id or uuid4()
    return envelope(
        "order.created",
        {
            "order_id": str(order_id or uuid4()),
            "user_id": str(session),
            "amount_minor": amount_minor,
            "currency": "EUR",
            "items": [
                {
                    "product_id": str(uuid4()),
                    "category": "ceramics",
                    "quantity": 2,
                    "unit_price_minor": amount_minor // 2,
                }
            ],
            "session_id": str(session),
        },
        occurred_at=occurred_at,
    )


def user_registered_envelope(
    *, user_id: UUID | None = None, occurred_at: datetime | None = None
) -> dict[str, Any]:
    """Payload, соответствующий `contracts/events/user.registered.json`."""
    session = user_id or uuid4()
    return envelope(
        "user.registered",
        {"user_id": str(session), "session_id": str(session)},
        occurred_at=occurred_at,
    )


def encode(envelope: dict[str, Any]) -> bytes:
    return json.dumps(envelope).encode()
