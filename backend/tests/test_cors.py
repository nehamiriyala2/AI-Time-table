"""CORS is off unless CORS_ORIGINS is set, and then allows only the listed origins."""
import dataclasses

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from tests.conftest import SETTINGS

pytestmark = pytest.mark.asyncio


async def preflight(session_factory, origins, origin):
    app = create_app(dataclasses.replace(SETTINGS, cors_origins=origins), session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.options("/api/v1/auth/login", headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                                                              "Access-Control-Request-Headers": "content-type"})


async def test_no_cors_by_default(session_factory):
    r = await preflight(session_factory, "", "https://demo.vercel.app")
    assert "access-control-allow-origin" not in r.headers


async def test_listed_origin_allowed_others_not(session_factory):
    ok = await preflight(session_factory, "https://demo.vercel.app/", "https://demo.vercel.app")
    assert ok.headers["access-control-allow-origin"] == "https://demo.vercel.app"
    bad = await preflight(session_factory, "https://demo.vercel.app", "https://evil.example")
    assert "access-control-allow-origin" not in bad.headers
