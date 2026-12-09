from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    # ASGITransport llama a la app directamente, sin levantar un servidor real.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_healthz(client: AsyncClient) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.integration
async def test_readyz_with_database(client: AsyncClient) -> None:
    """Necesita Postgres en marcha y las migraciones aplicadas (make up && make migrate)."""
    response = await client.get("/readyz")
    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["database"] == "ok"
    assert body["pgvector"]  # versión de pgvector, p. ej. "0.8.1"
