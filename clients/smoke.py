# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=2.3,<3"]
# ///
"""Live smoke test for a deployed core server. Exits non-zero on the first failure.

    MCP_BASE_URL=https://1-2-3-4.sslip.io ATLAS_CORE_TOKEN=... uv run clients/smoke.py
    uv run clients/smoke.py --insecure      # local Caddy with its own CA

Run by CI after every deploy and by `make up` at session start.
"""

from __future__ import annotations

import argparse
import os
import sys

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp_types import ElicitResult

MODERN = "2026-07-28"
EXPECTED_TOOLS = ["list_employees", "list_training_batches", "create_basket", "add_item", "view_basket",
                  "submit_basket"]
META = {
    "io.modelcontextprotocol/protocolVersion": MODERN,
    "io.modelcontextprotocol/clientInfo": {"name": "atlas-smoke", "version": "0"},
    "io.modelcontextprotocol/clientCapabilities": {},
}

failures: list[str] = []


def error_code(r) -> object:
    try:
        return r.json().get("error", {}).get("code")
    except ValueError:
        return f"HTTP {r.status_code}: {r.text[:120]}"


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  -> {detail}'}")
    if not ok:
        failures.append(name)


async def main(base: str, token: str, verify: bool) -> None:
    mcp_url = f"{base}/core/mcp"
    auth = {"Authorization": f"Bearer {token}"}

    async with httpx2.AsyncClient(verify=verify, timeout=20) as h:
        r = await h.get(f"{base}/core/healthz")
        check("healthz 200", r.status_code == 200, r.status_code)

        raw = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": MODERN}
        body = {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": META}}
        r = await h.post(mcp_url, json=body, headers={**raw, "Mcp-Method": "server/discover"})
        check("no token -> 401", r.status_code == 401, r.status_code)

        r = await h.post(mcp_url, json=body, headers={**raw, **auth, "Mcp-Method": "server/discover"})
        ok = r.status_code == 200 and MODERN in r.json().get("result", {}).get("supportedVersions", [])  # noqa: E501
        check("server/discover advertises 2026-07-28", ok, r.text[:200])
        check("no Mcp-Session-Id", "mcp-session-id" not in r.headers, dict(r.headers))

        r = await h.post(mcp_url, json=body, headers={**raw, **auth, "Mcp-Method": "tools/list"})
        check("header mismatch -> -32020", error_code(r) == -32020, error_code(r))

        bad = {**body, "params": {"_meta": {**META, "io.modelcontextprotocol/protocolVersion": "1999-01-01"}}}
        r = await h.post(mcp_url, json=bad,
                         headers={**raw, **auth, "Mcp-Method": "server/discover", "MCP-Protocol-Version": "1999-01-01"})
        check("bad version -> -32022", error_code(r) == -32022, error_code(r))

    async def confirm(_ctx, _params):
        return ElicitResult(action="accept", content={"confirm": True})

    http = httpx2.AsyncClient(verify=verify, headers=auth, timeout=30)
    async with http, Client(streamable_http_client(mcp_url, http_client=http), mode=MODERN,
                            elicitation_callback=confirm) as client:
        tools = [t.name for t in (await client.list_tools()).tools]
        check("tool order", tools == EXPECTED_TOOLS, tools)

        # Several calls on one handle: with round-robin they land on different replicas.
        basket_id = (await client.call_tool("create_basket", {"employee_id": "E001"})).structured_content["basket_id"]
        for sku in ("LAP-14", "MON-27", "HDS-01"):
            await client.call_tool("add_item", {"basket_id": basket_id, "sku": sku})
        basket = (await client.call_tool("view_basket", {"basket_id": basket_id})).structured_content
        check("basket handle across replicas", basket.get("items") == {"LAP-14": 1, "MON-27": 1, "HDS-01": 1}, basket)

        result = (await client.call_tool("submit_basket", {"basket_id": basket_id})).structured_content
        check("MRTR submit", result.get("submitted") is True, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--insecure", action="store_true", help="skip TLS verification (local Caddy CA)")
    args = parser.parse_args()
    base_url = os.environ.get("MCP_BASE_URL", "https://localhost").rstrip("/")
    tok = os.environ.get("ATLAS_CORE_TOKEN") or sys.exit("ATLAS_CORE_TOKEN is not set")
    print(f"smoke test against {base_url}")
    anyio.run(main, base_url, tok, not args.insecure)
    sys.exit(1 if failures else 0)
