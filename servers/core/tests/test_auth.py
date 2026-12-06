from __future__ import annotations

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from atlas_core.auth import BearerTokenAuth

TOKEN = "t" * 40


def ok(_request):
    return PlainTextResponse("ok")


@pytest.fixture
def client() -> TestClient:
    inner = Starlette(routes=[Route("/mcp", ok, methods=["POST"]), Route("/healthz", ok)])
    return TestClient(BearerTokenAuth(inner, TOKEN))


def test_missing_token_rejected(client):
    r = client.post("/mcp")
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Bearer")


def test_wrong_token_rejected(client):
    assert client.post("/mcp", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_right_token_accepted(client):
    assert client.post("/mcp", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_healthz_is_open(client):
    assert client.get("/healthz").status_code == 200


def test_short_token_refused():
    with pytest.raises(ValueError):
        BearerTokenAuth(ok, "short")
