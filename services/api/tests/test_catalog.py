from typing import Any

from httpx import AsyncClient


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_catalogue_is_public(client: AsyncClient, product: dict[str, Any]) -> None:
    listing = await client.get("/products")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1
    assert body["items"][0]["slug"] == "espresso-cup"

    single = await client.get("/products/espresso-cup")
    assert single.status_code == 200
    assert single.json()["price_minor"] == 1299


async def test_only_admin_can_create_products(client: AsyncClient, user_token: str) -> None:
    response = await client.post(
        "/products",
        headers=auth(user_token),
        json={"slug": "mug", "name": "Mug", "category": "ceramics", "price_minor": 900},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


async def test_anonymous_cannot_create_products(client: AsyncClient) -> None:
    response = await client.post(
        "/products",
        json={"slug": "mug", "name": "Mug", "category": "ceramics", "price_minor": 900},
    )
    assert response.status_code == 401


async def test_duplicate_slug_is_a_conflict(
    client: AsyncClient, product: dict[str, Any], admin_token: str
) -> None:
    response = await client.post(
        "/products",
        headers=auth(admin_token),
        json={"slug": "espresso-cup", "name": "Other", "category": "ceramics", "price_minor": 1},
    )
    assert response.status_code == 409


async def test_admin_updates_price_and_visibility(
    client: AsyncClient, product: dict[str, Any], admin_token: str
) -> None:
    response = await client.patch(
        "/products/espresso-cup",
        headers=auth(admin_token),
        json={"price_minor": 999, "is_active": False},
    )
    assert response.status_code == 200
    assert response.json()["price_minor"] == 999

    # неактивный товар исчезает из публичного каталога
    assert (await client.get("/products/espresso-cup")).status_code == 404
    assert (await client.get("/products")).json()["total"] == 0


async def test_currency_defaults_to_base_currency(client: AsyncClient, admin_token: str) -> None:
    response = await client.post(
        "/products",
        headers=auth(admin_token),
        json={"slug": "plate", "name": "Plate", "category": "ceramics", "price_minor": 500},
    )
    assert response.status_code == 201
    assert response.json()["currency"] == "EUR"


async def test_search_filters_by_name(client: AsyncClient, product: dict[str, Any]) -> None:
    assert (await client.get("/products", params={"q": "espresso"})).json()["total"] == 1
    assert (await client.get("/products", params={"q": "teapot"})).json()["total"] == 0
