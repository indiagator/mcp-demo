from __future__ import annotations

import secrets

import pytest
from fakeredis import FakeAsyncRedis


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def redis() -> FakeAsyncRedis:
    """One fake Redis shared by every server instance in a test: it stands in for the real shared Redis."""
    return FakeAsyncRedis()


@pytest.fixture(autouse=True)
def shared_request_state_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """All replicas share one requestState key, as in production."""
    monkeypatch.setenv("ATLAS_REQUEST_STATE_KEY", secrets.token_hex(32))
