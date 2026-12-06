"""Atlas Corp core MCP server, protocol 2026-07-28.

What this server demonstrates (see CLAUDE.md §2):
- Stateless core: no Mcp-Session-Id, no per-connection state. Any replica can answer any request.
- Handle pattern: create_basket -> add_item(basket_id) -> submit_basket(basket_id), state in Redis.
- MRTR: submit_basket asks for confirmation through an InputRequiredResult; the client retries
  with inputResponses. Sealed requestState must be readable by every replica, so all replicas
  share ATLAS_REQUEST_STATE_KEY.
- Caching: ttlMs / cacheScope hints on list and read results.
- Deterministic tool order: tools are registered once, in the order below, and listed in that order.
- x-mcp-header: list_employees mirrors `department` into an `Mcp-Param-Department` HTTP header,
  so a proxy can route or rate-limit without reading the body.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from mcp.server.caching import CacheHint
from mcp.server.mcpserver import (
    AcceptedElicitation,
    Context,
    Elicit,
    ElicitationResult,
    MCPServer,
    RequestStateSecurity,
    Resolve,
)
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from atlas_core import db
from atlas_core.store import BasketStore

logger = logging.getLogger(__name__)

SERVER_NAME = "atlas-core"


@dataclass
class AppState:
    baskets: BasketStore


class SubmitConfirmation(BaseModel):
    confirm: bool = Field(description="Submit this request and open a procurement ticket?")


def ask_to_confirm(basket_id: str) -> Elicit[SubmitConfirmation]:
    """Resolver for submit_basket. On 2026-07-28 the SDK turns this into an InputRequiredResult (MRTR).

    The message must render the same on every retry round, so it depends only on the arguments.
    """
    return Elicit(f"Submit equipment basket {basket_id} for approval?", SubmitConfirmation)


def _request_state_security() -> RequestStateSecurity | None:
    """Shared key for sealed MRTR requestState. Without it, a retry that lands on another replica fails."""
    key = os.environ.get("ATLAS_REQUEST_STATE_KEY")
    if not key:
        logger.warning("ATLAS_REQUEST_STATE_KEY not set: using a per-process key (single replica only)")
        return None
    return RequestStateSecurity(keys=[key])


def build_server(redis: Redis | None = None, db_path: Path | None = None) -> MCPServer[AppState]:
    """Create the server. Tests pass a fake `redis`; production reads REDIS_URL."""
    sqlite_path = db_path or Path(os.environ.get("ATLAS_DB_PATH", Path(tempfile.gettempdir()) / "atlas.sqlite"))

    @asynccontextmanager
    async def lifespan(_: MCPServer[AppState]) -> AsyncIterator[AppState]:
        client = redis or Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
        db.build_database(sqlite_path)
        try:
            yield AppState(baskets=BasketStore(client))
        finally:
            if redis is None:
                await client.aclose()

    mcp = MCPServer(
        SERVER_NAME,
        title="Atlas Corp Core",
        version="0.1.0",
        instructions=(
            "Atlas Corp HR and IT data. To request equipment: create_basket, then add_item for each "
            "asset (pass the basket_id back every time), then submit_basket."
        ),
        lifespan=lifespan,
        request_state_security=_request_state_security(),
        cache_hints={
            "server/discover": CacheHint(ttl_ms=300_000, scope="public"),
            "tools/list": CacheHint(ttl_ms=300_000, scope="public"),
            "prompts/list": CacheHint(ttl_ms=300_000, scope="public"),
            "resources/list": CacheHint(ttl_ms=300_000, scope="public"),
            "resources/templates/list": CacheHint(ttl_ms=300_000, scope="public"),
            # Employee records are personal data: cache per auth context only, and briefly.
            "resources/read": CacheHint(ttl_ms=60_000, scope="private"),
        },
    )

    def state(ctx: Context) -> AppState:
        return ctx.request_context.lifespan_context

    def query(sql: str, *args: Any) -> list[dict[str, Any]]:
        with db.connect(sqlite_path) as conn:
            return [dict(row) for row in conn.execute(sql, args)]

    # ---- Tools: registration order is the listing order. Append new tools at the end. ----

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def list_employees(
        department: Annotated[
            str,
            Field(description="Filter by department; empty for all", json_schema_extra={"x-mcp-header": "Department"}),
        ] = "",
    ) -> list[dict[str, Any]]:
        """List employees, optionally filtered by department."""
        if department:
            return query("SELECT * FROM employees WHERE department = ? ORDER BY id", department)
        return query("SELECT * FROM employees ORDER BY id")

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def list_training_batches() -> list[dict[str, Any]]:
        """List upcoming training batches."""
        return query("SELECT * FROM training_batches ORDER BY starts_on")

    @mcp.tool()
    async def create_basket(employee_id: str, ctx: Context) -> dict[str, str]:
        """Start an equipment request for an employee. Returns a basket_id to pass to add_item and submit_basket."""
        if not query("SELECT id FROM employees WHERE id = ?", employee_id):
            raise ValueError(f"Unknown employee_id {employee_id!r}")
        return {"basket_id": await state(ctx).baskets.create(employee_id)}

    @mcp.tool()
    async def add_item(
        basket_id: str, sku: str, ctx: Context, quantity: Annotated[int, Field(ge=1, le=10)] = 1
    ) -> dict[str, Any]:
        """Add an asset (by SKU, see the atlas://catalog resource) to a basket."""
        if not query("SELECT sku FROM assets WHERE sku = ?", sku):
            raise ValueError(f"Unknown sku {sku!r}")
        return await state(ctx).baskets.add_item(basket_id, sku, quantity)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def view_basket(basket_id: str, ctx: Context) -> dict[str, Any]:
        """Show the contents and status of a basket."""
        return await state(ctx).baskets.get(basket_id)

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=False, idempotent_hint=False))
    async def submit_basket(
        basket_id: str,
        ctx: Context,
        answer: Annotated[ElicitationResult[SubmitConfirmation], Resolve(ask_to_confirm)],
    ) -> dict[str, Any]:
        """Submit a basket after the user confirms. Opens a procurement ticket."""
        if not (isinstance(answer, AcceptedElicitation) and answer.data.confirm):
            return {"submitted": False, "basket_id": basket_id, "reason": "user did not confirm"}
        ticket = await state(ctx).baskets.submit(basket_id)
        return {"submitted": True, "ticket": ticket}

    # ---- Resources ----

    @mcp.resource("atlas://catalog", name="asset_catalog", mime_type="application/json")
    def asset_catalog() -> str:
        """Assets that can be requested, with SKU and unit cost (INR)."""
        return json.dumps(query("SELECT * FROM assets ORDER BY sku"))

    @mcp.resource("atlas://employees/{employee_id}", name="employee", mime_type="application/json")
    def employee(employee_id: str) -> str:
        """One employee record."""
        rows = query("SELECT * FROM employees WHERE id = ?", employee_id)
        if not rows:
            raise ValueError(f"Unknown employee_id {employee_id!r}")
        return json.dumps(rows[0])

    # ---- Prompts ----

    @mcp.prompt()
    def equipment_request(employee_id: str) -> str:
        """Walk through requesting standard equipment for an employee."""
        return (
            f"Request standard equipment for employee {employee_id}: read atlas://catalog, "
            "create_basket, add_item for a laptop and a headset, show the basket, then submit_basket."
        )

    # ---- Plain HTTP ----

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(_: Request) -> Response:
        return JSONResponse({"status": "ok", "server": SERVER_NAME})

    return mcp
