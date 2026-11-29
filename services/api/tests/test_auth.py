from httpx import AsyncClient


async def test_register_login_and_me(client: AsyncClient) -> None:
    register = await client.post(
        "/auth/register", json={"email": "Alice@Example.com", "password": "long-enough"}
    )
    assert register.status_code == 201, register.text
    body = register.json()
    assert body["email"] == "alice@example.com"  # нормализован
    assert body["role"] == "customer"
    assert "password_hash" not in body

    login = await client.post(
        "/auth/login", json={"email": "alice@example.com", "password": "long-enough"}
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]

    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "alice@example.com"


async def test_duplicate_email_is_a_conflict(client: AsyncClient) -> None:
    payload = {"email": "bob@example.com", "password": "long-enough"}
    assert (await client.post("/auth/register", json=payload)).status_code == 201
    duplicate = await client.post("/auth/register", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "conflict"


async def test_wrong_password_is_401(client: AsyncClient, user_token: str) -> None:
    response = await client.post(
        "/auth/login", json={"email": "customer@example.com", "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_unknown_email_is_401(client: AsyncClient) -> None:
    response = await client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": "whatever-1"}
    )
    assert response.status_code == 401


async def test_short_password_is_a_validation_error(client: AsyncClient) -> None:
    response = await client.post(
        "/auth/register", json={"email": "weak@example.com", "password": "short"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_missing_token_is_401(client: AsyncClient) -> None:
    response = await client.get("/auth/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
