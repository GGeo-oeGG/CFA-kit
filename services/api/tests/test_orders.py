from typing import Any

from httpx import AsyncClient
from jsonschema import validate
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domains.orders.models import OrderStatus
from app.events.models import OutboxEvent
from tests.conftest import load_contract


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _add_to_cart(
    client: AsyncClient, token: str, product: dict[str, Any], quantity: int = 1
) -> None:
    response = await client.post(
        "/cart",
        headers=auth(token),
        json={"product_id": product["id"], "quantity": quantity},
    )
    assert response.status_code == 200, response.text


async def _checkout(client: AsyncClient, token: str) -> dict[str, Any]:
    response = await client.post("/orders", headers=auth(token))
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_checkout_requires_a_non_empty_cart(client: AsyncClient, user_token: str) -> None:
    response = await client.post("/orders", headers=auth(user_token))
    assert response.status_code == 409


async def test_checkout_snapshots_the_cart_and_decrements_stock(
    client: AsyncClient, user_token: str, admin_token: str, product: dict[str, Any]
) -> None:
    await _add_to_cart(client, user_token, product, quantity=3)
    order = await _checkout(client, user_token)

    assert order["status"] == OrderStatus.pending.value
    assert order["total_minor"] == 3 * 1299
    assert order["currency"] == "EUR"
    assert order["items"][0]["product_name"] == "Espresso cup"
    assert order["items"][0]["unit_price_minor"] == 1299

    stock_after = await client.get("/products/espresso-cup")
    assert stock_after.json()["stock"] == 7

    # оформление очищает корзину
    cart = await client.get("/cart", headers=auth(user_token))
    assert cart.json()["items"] == []

    # снимок не следует за последующими изменениями цены
    await client.patch("/products/espresso-cup", headers=auth(admin_token), json={"price_minor": 1})
    stored = await client.get(f"/orders/{order['id']}", headers=auth(user_token))
    assert stored.json()["items"][0]["unit_price_minor"] == 1299


async def test_checkout_rejects_when_stock_disappeared(
    client: AsyncClient, user_token: str, admin_token: str, product: dict[str, Any]
) -> None:
    await _add_to_cart(client, user_token, product, quantity=5)
    await client.patch("/products/espresso-cup", headers=auth(admin_token), json={"stock": 2})

    response = await client.post("/orders", headers=auth(user_token))
    assert response.status_code == 409
    assert "stock" in response.json()["error"]["detail"]

    # неудачное оформление ничего не изменило: позиция осталась в корзине
    cart = await client.get("/cart", headers=auth(user_token))
    assert cart.json()["items"][0]["quantity"] == 5


async def test_pay_writes_order_paid_to_the_outbox(
    client: AsyncClient,
    user_token: str,
    product: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _add_to_cart(client, user_token, product, quantity=2)
    order = await _checkout(client, user_token)

    paid = await client.post(f"/orders/{order['id']}/pay", headers=auth(user_token))
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == OrderStatus.paid.value
    assert paid.json()["paid_at"] is not None

    async with session_factory() as session:
        events = list((await session.scalars(select(OutboxEvent))).all())
    paid_events = [event for event in events if event.event_type == "order.paid"]
    assert len(paid_events) == 1
    event = paid_events[0]
    assert event.event_type == "order.paid"
    assert event.published_at is None

    envelope = {
        "event_id": str(event.id),
        "event_type": event.event_type,
        "schema_version": 1,
        "occurred_at": event.occurred_at.isoformat(),
        "producer": "api",
        "payload": event.payload,
    }
    validate(instance=envelope, schema=load_contract("order.paid.json"))

    assert event.payload["order_id"] == order["id"]
    assert event.payload["amount_minor"] == 2 * 1299
    assert event.payload["items"][0]["product_id"] == product["id"]


async def test_paying_twice_is_a_conflict(
    client: AsyncClient,
    user_token: str,
    product: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _add_to_cart(client, user_token, product)
    order = await _checkout(client, user_token)

    assert (
        await client.post(f"/orders/{order['id']}/pay", headers=auth(user_token))
    ).status_code == 200
    second = await client.post(f"/orders/{order['id']}/pay", headers=auth(user_token))
    assert second.status_code == 409

    async with session_factory() as session:
        events = list((await session.scalars(select(OutboxEvent))).all())
    assert [event.event_type for event in events].count("order.paid") == 1


async def test_someone_elses_order_is_a_404(
    client: AsyncClient, user_token: str, admin_token: str, product: dict[str, Any]
) -> None:
    await _add_to_cart(client, user_token, product)
    order = await _checkout(client, user_token)

    # второй покупатель
    await client.post(
        "/auth/register", json={"email": "mallory@example.com", "password": "long-enough"}
    )
    login = await client.post(
        "/auth/login", json={"email": "mallory@example.com", "password": "long-enough"}
    )
    mallory = login.json()["access_token"]

    assert (await client.get(f"/orders/{order['id']}", headers=auth(mallory))).status_code == 404
    # администратору можно смотреть
    assert (
        await client.get(f"/orders/{order['id']}", headers=auth(admin_token))
    ).status_code == 200


async def test_order_listing_is_filtered_by_owner(
    client: AsyncClient, user_token: str, admin_token: str, product: dict[str, Any]
) -> None:
    await _add_to_cart(client, user_token, product)
    order = await _checkout(client, user_token)

    own = await client.get("/orders", headers=auth(user_token))
    assert [row["id"] for row in own.json()] == [order["id"]]

    everyone = await client.get("/orders", headers=auth(admin_token))
    assert order["id"] in [row["id"] for row in everyone.json()]
