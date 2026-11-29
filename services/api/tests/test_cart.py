from typing import Any

from httpx import AsyncClient


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_cart_starts_empty(client: AsyncClient, user_token: str) -> None:
    response = await client.get("/cart", headers=auth(user_token))
    assert response.status_code == 200
    assert response.json() == {"items": [], "total_minor": 0, "currency": None}


async def test_cart_requires_authentication(client: AsyncClient) -> None:
    assert (await client.get("/cart")).status_code == 401


async def test_add_accumulates_quantity(
    client: AsyncClient, user_token: str, product: dict[str, Any]
) -> None:
    headers = auth(user_token)
    payload = {"product_id": product["id"], "quantity": 2}
    first = await client.post("/cart", headers=headers, json=payload)
    assert first.status_code == 200
    assert first.json()["total_minor"] == 2 * 1299

    second = await client.post("/cart", headers=headers, json=payload)
    assert second.status_code == 200
    assert second.json()["items"][0]["quantity"] == 4
    assert second.json()["total_minor"] == 4 * 1299
    assert second.json()["currency"] == "EUR"


async def test_cannot_add_more_than_stock(
    client: AsyncClient, user_token: str, product: dict[str, Any]
) -> None:
    response = await client.post(
        "/cart",
        headers=auth(user_token),
        json={"product_id": product["id"], "quantity": 99},
    )
    assert response.status_code == 409
    assert "stock" in response.json()["error"]["detail"]


async def test_update_and_remove_line(
    client: AsyncClient, user_token: str, product: dict[str, Any]
) -> None:
    headers = auth(user_token)
    await client.post("/cart", headers=headers, json={"product_id": product["id"], "quantity": 1})

    patched = await client.patch(
        f"/cart/items/{product['id']}", headers=headers, json={"quantity": 3}
    )
    assert patched.status_code == 200
    assert patched.json()["items"][0]["quantity"] == 3

    removed = await client.delete(f"/cart/items/{product['id']}", headers=headers)
    assert removed.status_code == 204
    empty = await client.get("/cart", headers=headers)
    assert empty.json()["items"] == []


async def test_patching_a_missing_line_is_404(
    client: AsyncClient, user_token: str, product: dict[str, Any]
) -> None:
    response = await client.patch(
        f"/cart/items/{product['id']}", headers=auth(user_token), json={"quantity": 1}
    )
    assert response.status_code == 404


async def test_each_user_has_their_own_cart(
    client: AsyncClient, user_token: str, admin_token: str, product: dict[str, Any]
) -> None:
    await client.post(
        "/cart",
        headers=auth(user_token),
        json={"product_id": product["id"], "quantity": 2},
    )
    admin_cart = await client.get("/cart", headers=auth(admin_token))
    assert admin_cart.json()["items"] == []
