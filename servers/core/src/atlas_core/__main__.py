"""Run the core server over Streamable HTTP: MCP at /mcp, health at /healthz."""

from __future__ import annotations

import logging
import os

import uvicorn
from mcp.server.transport_security import TransportSecuritySettings

from atlas_core.auth import BearerTokenAuth
from atlas_core.server import SERVER_NAME, build_server
from atlas_core.telemetry import setup_logging, setup_tracing


def main() -> None:
    setup_logging()
    setup_tracing(SERVER_NAME)

    # Behind Caddy the Host header is the public name; list it to keep DNS-rebinding protection on.
    allowed_hosts = [h for h in os.environ.get("ATLAS_ALLOWED_HOSTS", "").split(",") if h]
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=bool(allowed_hosts), allowed_hosts=allowed_hosts
    )

    app = build_server().streamable_http_app(
        # 2026-07-28 requests are stateless regardless; this also keeps older clients
        # from getting an Mcp-Session-Id, so no replica ever holds session state.
        stateless_http=True,
        json_response=True,
        transport_security=security,
        host="0.0.0.0",
    )

    token = os.environ.get("ATLAS_CORE_TOKEN")
    if token:
        app = BearerTokenAuth(app, token)
    elif os.environ.get("ATLAS_AUTH_DISABLED") != "1":
        raise SystemExit("ATLAS_CORE_TOKEN is not set (set ATLAS_AUTH_DISABLED=1 to run without auth locally)")
    else:
        logging.getLogger(__name__).warning("Running WITHOUT auth (ATLAS_AUTH_DISABLED=1)")

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), log_level="info")


if __name__ == "__main__":
    main()
