from __future__ import annotations

import pytest
from httpx import AsyncClient


async def test_generates_request_id(client: AsyncClient) -> None:
    resp = await client.get("/health/live")
    rid = resp.headers["x-request-id"]
    assert len(rid) == 32
    assert rid.isalnum()


async def test_trusts_well_formed_incoming_request_id(client: AsyncClient) -> None:
    resp = await client.get("/health/live", headers={"X-Request-ID": "web-abc123-xyz"})
    assert resp.headers["x-request-id"] == "web-abc123-xyz"


@pytest.mark.parametrize("bad", ["short", "has spaces in it", "x" * 65, "injectéheader"])
async def test_replaces_malformed_incoming_request_id(client: AsyncClient, bad: str) -> None:
    resp = await client.get("/health/live", headers=[(b"X-Request-ID", bad.encode("latin-1"))])
    assert resp.headers["x-request-id"] != bad
    assert len(resp.headers["x-request-id"]) == 32


async def test_each_request_gets_its_own_id(client: AsyncClient) -> None:
    first = (await client.get("/health/live")).headers["x-request-id"]
    second = (await client.get("/health/live")).headers["x-request-id"]
    assert first != second
