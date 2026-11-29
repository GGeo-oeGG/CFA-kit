from httpx import AsyncClient


async def test_health_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "cfa-kit-api"


async def test_readiness_reports_the_dependencies(client: AsyncClient) -> None:
    response = await client.get("/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["database"] == "ok"
    # ASGITransport не запускает lifespan, поэтому в тестах relay нет.
    assert body["broker"] == "disabled"
    assert isinstance(body["outbox_backlog"], int)


async def test_openapi_is_generated(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/health" in paths
    assert "/ready" in paths
    assert "/auth/register" in paths
    assert "/products" in paths
    assert "/cart" in paths
    assert "/orders" in paths
