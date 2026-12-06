# atlas-core

Atlas Corp core MCP server on protocol **2026-07-28**, built on the Python SDK v2 (`mcp>=2.3`).
MCP endpoint `/mcp`, health check `/healthz`. Public path behind Caddy: `/core/mcp`.

## What it demonstrates

| Feature | Where |
|---|---|
| Stateless core: no `Mcp-Session-Id`, any replica serves any request | `__main__.py` (`stateless_http=True`), all state in Redis |
| Handle pattern | `create_basket` → `add_item(basket_id)` → `view_basket` / `submit_basket` (`store.py`) |
| MRTR elicitation | `submit_basket`: `Resolve(ask_to_confirm)` returns `Elicit(...)`; on 2026-07-28 the SDK returns `input_required` and resumes on retry with `inputResponses` |
| Caching hints | `cache_hints=` in `server.py`: lists are `public` for 5 min, `resources/read` is `private` for 1 min |
| Deterministic tool order | tools listed in registration order; `test_tools_listed_in_fixed_order_with_cache_hints` pins it |
| `x-mcp-header` | `list_employees.department` → `Mcp-Param-Department` request header |
| Tracing | the SDK opens a span per request and continues `traceparent` from `_meta`; `telemetry.py` exports via OTLP |

Tools, in listing order: `list_employees`, `list_training_batches`, `create_basket`, `add_item`,
`view_basket`, `submit_basket`. Resources: `atlas://catalog`, `atlas://employees/{employee_id}`.
Prompt: `equipment_request`.

Reference data (employees, training batches, assets) is a SQLite file rebuilt from `db.SEED` on start,
so every replica holds the same rows. Baskets and tickets live in Redis.

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `REDIS_URL` | `redis://localhost:6379/0` | shared by all replicas |
| `ATLAS_CORE_TOKEN` | **required** | bearer token (≥ 32 chars) checked on every path except `/healthz`; `ATLAS_AUTH_DISABLED=1` runs without auth locally |
| `ATLAS_REQUEST_STATE_KEY` | per-process random key | **must be the same on every replica** (≥ 32 bytes, e.g. `secrets.token_hex(32)`), or an MRTR retry that lands on another replica is rejected |
| `ATLAS_ALLOWED_HOSTS` | empty (DNS-rebinding check off) | comma-separated `Host` values, e.g. `mcp-lab.example.com` |
| `ATLAS_DB_PATH` | `$TMPDIR/atlas.sqlite` | |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset (no export) | e.g. `http://otel:4318` |
| `PORT`, `LOG_LEVEL` | `8000`, `INFO` | logs go to stderr |

## Develop

```bash
uv sync
uv run pytest                      # in-process: two server instances share one fake Redis
uv run pytest -k mrtr              # a single test
REDIS_URL=redis://localhost:6379/0 uv run atlas-core
docker build -t atlas-core .
```

The tests run on `2026-07-28` and cover tool order and cache hints, the `x-mcp-header`
declaration, the handle used across two replicas, MRTR accept/decline, and an MRTR retry
answered by a different replica.

Checked by hand over HTTP (two containers, one Redis), not yet automated:
no `Mcp-Session-Id` in responses; `Mcp-Method` that disagrees with the body → HTTP 400, `-32020`;
an unsupported protocol version → HTTP 400, `-32022`.

## server/discover

Captured from a local run (raw POST with `Mcp-Method: server/discover`):

```json
{
  "cacheScope": "public",
  "capabilities": {
    "prompts": {"listChanged": true},
    "resources": {"listChanged": true, "subscribe": true},
    "tools": {"listChanged": true}
  },
  "instructions": "Atlas Corp HR and IT data. To request equipment: create_basket, then add_item for each asset (pass the basket_id back every time), then submit_basket.",
  "resultType": "complete",
  "supportedVersions": ["2026-07-28"],
  "ttlMs": 300000,
  "_meta": {
    "io.modelcontextprotocol/serverInfo": {"name": "atlas-core", "title": "Atlas Corp Core", "version": "0.1.0"}
  }
}
```

Note: `listChanged` / `subscribe` are advertised by the SDK's default in-process subscription bus,
which does not fan out across replicas. Nothing in this server changes its lists today; if that
changes, back `subscriptions=` with Redis pub/sub.
