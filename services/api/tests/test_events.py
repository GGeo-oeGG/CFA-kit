"""Каждое изменение состояния, важное для аналитики, пишет ровно одну строку outbox.

Каждый payload проверяется по зафиксированной JSON Schema, поэтому сборщик не может
отклониться от `contracts/events/*.json`, не вызвав ошибку здесь.
"""

from typing import Any

from httpx import AsyncClient
from jsonschema import validate
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.events.models import OutboxEvent
from tests.conftest import load_contract


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _events(session_factory: async_sessionmaker[AsyncSession]) -> list[OutboxEvent]:
    async with session_factory() as session:
        return list((await session.scalars(select(OutboxEvent))).all())


def _of_type(events: list[OutboxEvent], event_type: str) -> list[OutboxEvent]:
    return [event for event in events if event.event_type == event_type]


def _envelope(event: OutboxEvent) -> dict[str, Any]:
    return {
        "event_id": str(event.id),
        "event_type": event.event_type,
        "schema_version": 1,
        "occurred_at": event.occurred_at.isoformat(),
        "producer": "api",
        "payload": event.payload,
    }


async def test_register_emits_user_registered(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    response = await client.post(
        "/auth/register", json={"email": "cohort@example.com", "password": "long-enough"}
    )
    assert response.status_code == 201, response.text

    events = await _events(session_factory)
    assert [event.event_type for event in events] == ["user.registered"]
    event = events[0]
    validate(instance=_envelope(event), schema=load_contract("user.registered.json"))

    assert event.payload["user_id"] == response.json()["id"]
    assert event.payload["session_id"] == response.json()["id"]
    # В сообщении нет PII: когорте нужен идентификатор, а не адрес.
    assert "email" not in event.payload


async def test_product_view_is_recorded_only_for_authenticated_users(
    client: AsyncClient,
    user_token: str,
    product: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    anonymous = await client.get("/products/espresso-cup")
    assert anonymous.status_code == 200
    assert _of_type(await _events(session_factory), "product.viewed") == []

    seen = await client.get("/products/espresso-cup", headers=auth(user_token))
    assert seen.status_code == 200

    views = _of_type(await _events(session_factory), "product.viewed")
    assert len(views) == 1
    validate(instance=_envelope(views[0]), schema=load_contract("product.viewed.json"))
    assert views[0].payload["product_id"] == product["id"]
    assert views[0].payload["slug"] == "espresso-cup"
    assert views[0].payload["category"] == "ceramics"

    # Второй просмотр — второй факт, а не обновление первого.
    await client.get("/products/espresso-cup", headers=auth(user_token))
    assert len(_of_type(await _events(session_factory), "product.viewed")) == 2


async def test_a_missing_product_records_no_view(
    client: AsyncClient, user_token: str, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    assert (await client.get("/products/ghost", headers=auth(user_token))).status_code == 404
    assert _of_type(await _events(session_factory), "product.viewed") == []


async def test_adding_to_cart_emits_item_added(
    client: AsyncClient,
    user_token: str,
    product: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    response = await client.post(
        "/cart",
        headers=auth(user_token),
        json={"product_id": product["id"], "quantity": 2},
    )
    assert response.status_code == 200, response.text

    added = _of_type(await _events(session_factory), "cart.item_added")
    assert len(added) == 1
    validate(instance=_envelope(added[0]), schema=load_contract("cart.item_added.json"))
    assert added[0].payload["product_id"] == product["id"]
    # Количество, добавленное этим запросом, а не итоговое количество в позиции.
    assert added[0].payload["quantity"] == 2
    assert added[0].payload["unit_price_minor"] == 1299


async def test_checkout_emits_order_created_before_payment(
    client: AsyncClient,
    user_token: str,
    product: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await client.post(
        "/cart",
        headers=auth(user_token),
        json={"product_id": product["id"], "quantity": 2},
    )
    order = await client.post("/orders", headers=auth(user_token))
    assert order.status_code == 201, order.text

    created = _of_type(await _events(session_factory), "order.created")
    assert len(created) == 1
    validate(instance=_envelope(created[0]), schema=load_contract("order.created.json"))
    assert created[0].payload["order_id"] == order.json()["id"]
    assert created[0].payload["amount_minor"] == 2 * 1299
    assert _of_type(await _events(session_factory), "order.paid") == []

    paid = await client.post(f"/orders/{order.json()['id']}/pay", headers=auth(user_token))
    assert paid.status_code == 200
    assert len(_of_type(await _events(session_factory), "order.paid")) == 1


async def test_a_failed_checkout_emits_no_order_created(
    client: AsyncClient,
    user_token: str,
    admin_token: str,
    product: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await client.post(
        "/cart",
        headers=auth(user_token),
        json={"product_id": product["id"], "quantity": 5},
    )
    await client.patch("/products/espresso-cup", headers=auth(admin_token), json={"stock": 1})

    assert (await client.post("/orders", headers=auth(user_token))).status_code == 409
    # Откат унёс с собой строку outbox: именно поэтому
    # `checkout.started` не входит в воронку.
    assert _of_type(await _events(session_factory), "order.created") == []
