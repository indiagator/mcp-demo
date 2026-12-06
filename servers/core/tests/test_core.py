"""Core behaviour, tested in-process with the v2 Client on protocol 2026-07-28.

Two separate server instances sharing one Redis stand in for two replicas.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp_types import ElicitResult, InputRequiredResult

from atlas_core.server import build_server

pytestmark = pytest.mark.anyio

MODERN = "2026-07-28"

EXPECTED_TOOL_ORDER = [
    "list_employees",
    "list_training_batches",
    "create_basket",
    "add_item",
    "view_basket",
    "submit_basket",
]


def replica(redis, tmp_path: Path, n: int) -> MCPServer:
    return build_server(redis=redis, db_path=tmp_path / f"replica{n}.sqlite")


def data(result) -> object:
    assert not result.is_error, result.content
    return result.structured_content.get("result", result.structured_content)


async def test_tools_listed_in_fixed_order_with_cache_hints(redis, tmp_path):
    async with Client(replica(redis, tmp_path, 1), mode=MODERN) as client:
        listing = await client.list_tools()
    assert [t.name for t in listing.tools] == EXPECTED_TOOL_ORDER
    assert listing.ttl_ms == 300_000
    assert listing.cache_scope == "public"


async def test_list_employees_declares_department_header(redis, tmp_path):
    async with Client(replica(redis, tmp_path, 1), mode=MODERN) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        engineers = data(await client.call_tool("list_employees", {"department": "Engineering"}))
    assert tools["list_employees"].input_schema["properties"]["department"]["x-mcp-header"] == "Department"
    assert [e["id"] for e in engineers] == ["E001", "E002"]


async def test_resolved_parameter_is_hidden_from_the_model(redis, tmp_path):
    async with Client(replica(redis, tmp_path, 1), mode=MODERN) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools["submit_basket"].input_schema["properties"]) == {"basket_id"}


async def test_basket_handle_works_across_replicas(redis, tmp_path):
    """No hidden session: create on one replica, add on another, view on the first."""
    async with (
        Client(replica(redis, tmp_path, 1), mode=MODERN) as a,
        Client(replica(redis, tmp_path, 2), mode=MODERN) as b,
    ):
        basket_id = data(await a.call_tool("create_basket", {"employee_id": "E001"}))["basket_id"]
        await b.call_tool("add_item", {"basket_id": basket_id, "sku": "LAP-14"})
        basket = data(await a.call_tool("view_basket", {"basket_id": basket_id}))
    assert basket["items"] == {"LAP-14": 1}


async def test_submit_basket_mrtr_confirmation(redis, tmp_path):
    asked: list[str] = []

    async def confirm(_ctx, params):
        asked.append(params.message)
        return ElicitResult(action="accept", content={"confirm": True})

    async with Client(replica(redis, tmp_path, 1), mode=MODERN, elicitation_callback=confirm) as client:
        basket_id = data(await client.call_tool("create_basket", {"employee_id": "E003"}))["basket_id"]
        await client.call_tool("add_item", {"basket_id": basket_id, "sku": "HDS-01", "quantity": 2})
        result = data(await client.call_tool("submit_basket", {"basket_id": basket_id}))

    assert asked == [f"Submit equipment basket {basket_id} for approval?"]
    assert result["submitted"] is True
    assert result["ticket"]["items"] == {"HDS-01": 2}


async def test_submit_basket_declined(redis, tmp_path):
    async def decline(_ctx, _params):
        return ElicitResult(action="decline")

    async with Client(replica(redis, tmp_path, 1), mode=MODERN, elicitation_callback=decline) as client:
        basket_id = data(await client.call_tool("create_basket", {"employee_id": "E003"}))["basket_id"]
        await client.call_tool("add_item", {"basket_id": basket_id, "sku": "HDS-01"})
        result = data(await client.call_tool("submit_basket", {"basket_id": basket_id}))
        basket = data(await client.call_tool("view_basket", {"basket_id": basket_id}))
    assert result["submitted"] is False
    assert basket["status"] == "open"


async def test_catalog_resource(redis, tmp_path):
    async with Client(replica(redis, tmp_path, 1), mode=MODERN) as client:
        result = await client.read_resource("atlas://catalog")
    skus = [a["sku"] for a in json.loads(result.contents[0].text)]
    assert skus == ["HDS-01", "LAP-14", "LIC-IDE", "MON-27"]


async def test_mrtr_retry_can_land_on_another_replica(redis, tmp_path):
    """Round 1 on replica 1 returns input_required; the retry with inputResponses goes to replica 2."""

    async def unused(_ctx, _params):  # advertises elicitation; this test answers the request by hand
        raise AssertionError("answered manually")

    async with (
        Client(replica(redis, tmp_path, 1), mode=MODERN, elicitation_callback=unused) as a,
        Client(replica(redis, tmp_path, 2), mode=MODERN, elicitation_callback=unused) as b,
    ):
        basket_id = data(await a.call_tool("create_basket", {"employee_id": "E004"}))["basket_id"]
        await a.call_tool("add_item", {"basket_id": basket_id, "sku": "LIC-IDE"})

        first = await a.session.call_tool("submit_basket", {"basket_id": basket_id}, allow_input_required=True)
        assert isinstance(first, InputRequiredResult)
        (key,) = first.input_requests
        answers = {key: ElicitResult(action="accept", content={"confirm": True})}

        final = await b.session.call_tool(
            "submit_basket",
            {"basket_id": basket_id},
            input_responses=answers,
            request_state=first.request_state,
            allow_input_required=True,
        )
    assert data(final)["submitted"] is True
