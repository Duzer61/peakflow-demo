import asyncio

from httpx import ASGITransport, AsyncClient

from peakflow.app import create_app


async def request_health() -> None:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "bootstrap"}


def test_app_starts_without_external_services() -> None:
    asyncio.run(request_health())
