# CLAUDE.md — MCP 2026-07-28 Lab (Atlas Corp)

A hands-on lab for building, deploying and testing several MCP servers on one AWS EC2
instance, then connecting them to Claude (Claude Code and the Claude apps) to try out the
2026-07-28 spec: the stateless core, MRTR, caching, routing headers, official
extensions and a custom vendor extension.

Owner: Prateek (Tech Miristan). The lab doubles as teaching material for the
Advanced Enterprise MCP course, so keep the code readable, commented and easy to demo.

**Status:** the layout in §1 is the *target*. Built so far: `servers/core` (+ bearer auth), root compose/Caddyfile
(caddy → 2× core → redis), `clients/smoke.py`, `infra/` (AWS CLI scripts), CI/CD (`.github/workflows/ci.yml`). Before
running a command from this file, check that the files it needs exist. Remote:
`origin` → https://github.com/indiagator/mcp-demo.git (branch `master`). Update this line as pieces land.

---

## 0. Ground rules for Claude Code in this repo

- **Session lifecycle:** at the start of every session, follow [`startup.md`](startup.md) (`make up`).
  When the user wraps up, follow [`shutdown.md`](shutdown.md) (`make down`).
- **Work follows the AI-native SDLC playbook** (Claude Academy; see [`intent/README.md`](intent/README.md)).
  Non-trivial work starts as `intent/NNN-name/intent.md` (from `intent/TEMPLATE.md`), then gets
  `spec.md` (Design) and `plan.md` (approved plan-mode plan) before code. Three human gates, all the owner's:
  intent accepted → spec approved → plan approved. "Record an intent" means write the intent.md, add it to
  the index, and stop there. Before starting work, check whether an intent covers it and keep its `Status:` current.

- **Target protocol version `2026-07-28`** unless a task says otherwise. Only `servers/legacy-v1`
  stays on `2025-11-25`, for side-by-side comparison.
- **Check APIs before using them.** The v2 SDKs are new. Before writing SDK code, read the
  installed package's docs or source (`pip show -f mcp`, `node_modules/@modelcontextprotocol/*`)
  or https://py.sdk.modelcontextprotocol.io/v2/ . Don't guess class names from v1 memory:
  - Python v2: `mcp.server.fastmcp.*` → `mcp.server.mcpserver.*`, `ctx.fastmcp` → `ctx.mcp_server`,
    `get_context()` is gone (declare a `ctx: Context` parameter), and the client is a single `mcp.Client`.
  - TypeScript: check the current server and handler API (e.g. `createMcpHandler`) in the installed SDK.
- **No protocol session state.** No `Mcp-Session-Id`, no per-connection lists, no in-memory
  conversation state. When state must persist across calls, a tool returns an explicit
  handle (`basket_id`, `job_id`) that the model passes back. Store the state behind the
  handle in Redis so any replica can serve any request.
- **Don't use deprecated features** (Roots, Sampling, Logging, HTTP+SSE, DCR) except in `legacy-v1`,
  and in the explicit "deprecation" experiments.
- **Log to stderr and use OpenTelemetry**, not MCP logging. Pass `traceparent` / `tracestate` /
  `baggage` through `_meta`.
- **Return tool lists in a fixed order**, and set sensible `ttlMs` / `cacheScope` on list and read results.
- **Never commit secrets or account identifiers.** Use `.env` locally (gitignored) and SSM Parameter Store on EC2.
  The repo and its CI logs are public: no AWS account ID, role/instance ARNs, instance IDs, live IPs/URLs or
  tokens in files, commit messages or log output. Scripts look these up at run time; CI keeps the role ARN
  in a GitHub secret and masks the live host before printing anything.
- Ask before running anything that creates paid AWS resources or opens new ports.

---

## 1. Repository layout

```
mcp-demo/
├── CLAUDE.md
├── README.md
├── Makefile                    # start/stop the EC2 instance, common shortcuts
├── docker-compose.yml          # all servers + redis + otel + caddy
├── Caddyfile                   # TLS + path routing
├── .env.example
├── .github/workflows/ci.yml    # test → arm64 image to GHCR → deploy over SSM → live smoke test
├── infra/
│   ├── config.sh               # region, names, instance type (sourced by the scripts)
│   └── scripts/
│       ├── provision.sh        # one-time AWS CLI setup: SSM params, IAM, SG (no instance)
│       ├── user-data.sh        # every new instance: docker, compose, swap, git clone, 8 h self-terminate
│       ├── deploy-on-box.sh    # on the instance: write .env from SSM, compose pull/up, wait healthy
│       └── lab.sh              # up / down / deploy / smoke / status / url (behind the Makefile)
├── servers/
│   ├── core/                   # Python v2: tools/resources/prompts, handles, caching, MRTR
│   ├── tasks/                  # Python v2: Tasks extension (long-running work)
│   ├── skills/                 # Python v2: Skills extension (serves SKILL.md bundles)
│   ├── apps/                   # TypeScript: MCP Apps (sandboxed HTML UI)
│   ├── events/                 # TypeScript: Events extension (webhook delivery) — optional, beta
│   ├── vendor-ext/             # Python v2: custom extension `com.techmiristan/audit`
│   └── legacy-v1/              # Python v1 SDK (mcp<2), 2025-11-25, for comparison
├── clients/
│   ├── smoke.py                # live smoke test (CI after deploy, and `make up`)
│   ├── probe.py                # Python v2 Client: discover, list, call, custom extension requests
│   └── loadtest.py             # round-robin / statelessness test across replicas
├── intent/                     # AI-native SDLC: NNN-name/{intent,spec,plan}.md (see intent/README.md)
├── skills/                     # source SKILL.md folders served by servers/skills
└── experiments/                # one markdown log per experiment (see §6)
```

Each server has its own `Dockerfile`, `README.md` and `tests/`, and a health endpoint at
`/healthz`. The MCP endpoint is always `/mcp`.

---

## 2. Servers

| Service      | Lang | Public path             | What it demonstrates |
|--------------|------|-------------------------|----------------------|
| `core`       | Py   | `/core/mcp`             | Stateless core, `server/discover`, handle pattern (`create_basket` → `add_item(basket_id)`), MRTR elicitation (`input_required` → retry with `inputResponses`), `ttlMs`/`cacheScope`, deterministic tool order, `x-mcp-header` |
| `tasks`      | Py   | `/tasks/mcp`            | `io.modelcontextprotocol/tasks`: `tools/call` returns a task handle; client uses `tasks/get` / `tasks/update` / `tasks/cancel`. Example: "generate course report" taking ~60 s |
| `skills`     | Py   | `/skills/mcp`           | `io.modelcontextprotocol/skills`: `skills/list`, `skills/get`, `skill://` resources. Ships 2–3 skills explaining how to use the `core` tools |
| `apps`       | TS   | `/apps/mcp`             | MCP Apps (`io.modelcontextprotocol/ui`): a tool with a declared UI template, e.g. a batch-attendance dashboard |
| `events`     | TS   | `/events/mcp`           | `io.modelcontextprotocol/events` (Beta): `events/list`, `events/subscribe`, signed webhooks |
| `vendor-ext` | Py   | `/vendor/mcp`           | Custom extension `com.techmiristan/audit`: extra tool + custom method appear **only** when the client advertises the extension |
| `legacy-v1`  | Py   | `/legacy/mcp`           | Old era: `initialize` handshake, `Mcp-Session-Id`, Sampling/Roots — to diff against `core` |

The domain is Atlas Corp (from the course): employees, training batches, assets and
tickets. Use SQLite seed data in each container; keep it small and deterministic.

`core` runs as **2 replicas** (1 GB box) behind Caddy round-robin to prove statelessness.

---

## 3. Local development

```bash
cp .env.example .env                 # fill in the two secrets
make local                           # caddy + 2x core + redis at https://localhost:8443/core/mcp
MCP_BASE_URL=https://localhost:8443 ATLAS_CORE_TOKEN=... uv run clients/smoke.py --insecure
make local-down

# Python servers: each has its own pyproject.toml and uv-managed .venv.
# legacy-v1 pins mcp<2 while the others use mcp>=2, so they cannot share one interpreter;
# ignore PyCharm's shared `langchain-learning` SDK and point each server at its own .venv.
cd servers/core && uv sync && uv run pytest
# TypeScript servers
cd servers/apps && npm ci && npm test

# Inspector (reference client for 2026-07-28: web + CLI + TUI)
npx @modelcontextprotocol/inspector     # check the exact package/binary name in its README
```

In the Inspector, use **Protocol Era** (`legacy` / `auto` / `modern`) and **Advertised
Extensions** to compare behaviour. `clients/probe.py` covers anything the Inspector doesn't
show (vendor extensions, raw headers).

Tests each server must have:
- `server/discover` returns the version, capabilities and declared extensions
- the same request sent to two different replicas succeeds (no hidden session)
- headers vs body mismatch (`Mcp-Method`/`Mcp-Name`) → `HeaderMismatchError` (`-32020`)
- an unsupported protocol version → `UnsupportedProtocolVersionError` (`-32022`)

---

## 4. Deploying to EC2

One dedicated, disposable instance that **exists only during a lab session**: `make up` launches a fresh
one, `make down` **terminates** it and its 8 GB volume is deleted with it (nothing on the box is durable:
Redis data and certificates start empty each session). An 8 h self-terminate in `user-data.sh` catches a
forgotten `make down`. No CloudFront, load balancer, Elastic IP, NAT, domain or registry bill.

- `ap-south-1`, **t4g.micro** (arm64, 1 GB + 1 GB swap), Amazon Linux 2023, 8 GB encrypted gp3,
  standard CPU credits (no surplus-credit charges), IMDSv2 only. Tag `Project=mcp-demo`.
- **No SSH / no port 22.** Shell and deploys go through SSM. Security group `mcp-demo-sg`: inbound **443 only**.
- **No Elastic IP**: every instance gets a new public IP. The URL is `https://<ip-with-dashes>.sslip.io/core/mcp`;
  Caddy gets a Let's Encrypt certificate for it via TLS-ALPN on 443. `make up` re-registers the new URL with Claude Code.
- Secrets live only in SSM Parameter Store (`/mcp-demo/ATLAS_REQUEST_STATE_KEY`, `/mcp-demo/ATLAS_CORE_TOKEN`);
  `deploy-on-box.sh` writes them into `/opt/mcp-demo/.env` (mode 600) on each deploy.
- IAM: the instance role reads `/mcp-demo/*` only. `mcp-demo-github-deploy` is assumable only by GitHub Actions
  (OIDC) on `indiagator/mcp-demo` `master`, may `ssm:SendCommand` only to instances tagged `Project=mcp-demo`,
  and read the core token for the smoke test. No AWS keys are stored in GitHub.
- Images: built on GitHub's arm64 runner, pushed to `ghcr.io/indiagator/mcp-demo-core:{sha,latest}`
  (free for a public repo; the package must be public so the box can pull anonymously).

```bash
make provision   # once: SSM params, IAM roles, SG (all free while idle); sets GitHub secret AWS_DEPLOY_ROLE_ARN
make up          # session start: launch EC2 (~3 min), deploy latest, smoke-test, `claude mcp add atlas-core ...`
make down        # session end: terminate EC2 + volume, remove the Claude Code entry
make status | url | smoke | deploy
```

CI/CD on every push to `master`: tests → arm64 image → if the instance is running, deploy that sha over
SSM and run `clients/smoke.py` against the live URL; if no instance is up, deploy is skipped and the
next `make up` picks up `latest`.

Caddy routes by path (`/core/*` → core replicas, etc.), keeps the `Mcp-Method`, `Mcp-Name` and
`MCP-Protocol-Version` headers, and does **not** add sticky sessions.

Not deployed yet (too big for 1 GB, add when needed): OTel Collector / Jaeger, the other servers.

---

## 5. Auth and connecting to Claude

Use the auth layers in stages:

1. **Stage A — bearer token (Claude Code only).** A static token per server, checked in middleware
   (`servers/core/src/atlas_core/auth.py`; `make up` registers `atlas-core` for you).
   ```bash
   claude mcp add --transport http atlas-core https://<ip-with-dashes>.sslip.io/core/mcp \
     --header "Authorization: Bearer $ATLAS_CORE_TOKEN"
   claude mcp add --transport http atlas-tasks  https://mcp-lab.<domain>/tasks/mcp  --header "..."
   claude mcp add --transport http atlas-skills https://mcp-lab.<domain>/skills/mcp --header "..."
   claude mcp list
   ```
   (Check the current flags with `claude mcp add --help`.)
2. **Stage B — OAuth 2.1 for custom connectors in the Claude apps.** Put an authorization server in
   front (Amazon Cognito or a self-hosted lab IdP). Implement the 2026-07-28 auth requirements:
   protected-resource metadata, **Client ID Metadata Documents** (not DCR), RFC 9207 `iss`
   validation, and credentials bound to their issuer. Then add the server as a custom connector in Claude.
3. **Stage C (optional) — Enterprise-Managed Authorization** with an IdP that issues ID-JAGs. Research only, unless an IdP sandbox is available.

Never expose an authless server publicly, except briefly behind an IP allowlist.

---

## 6. Experiments (log each one in `experiments/NN-name.md`: hypothesis, steps, wire capture, result)

1. **Stateless proof** — hit `core` repeatedly through round-robin; kill a replica mid-run; confirm nothing breaks.
2. **Handles vs sessions** — compare the basket flow on `core` (handle) with `legacy-v1` (session); observe how Claude threads the `basket_id`.
3. **server/discover vs initialize** — capture both eras' first exchange in the Inspector; diff them.
4. **MRTR** — a tool needs confirmation → `input_required` → the client retries with `inputResponses`. Try it in the Inspector and in Claude.
5. **Caching** — vary `ttlMs` / `cacheScope`; count `tools/list` calls from each client.
6. **Header routing** — add a Caddy rule that rate-limits `Mcp-Name: expensive_report` without reading the body.
7. **Tasks** — start a long job from Claude Code; poll, update and cancel it; compare with a blocking tool.
8. **Skills over MCP** — serve a skill that teaches the best order to call `core` tools; compare Claude's behaviour with the skill on and off; edit the skill and confirm Claude asks for approval again.
9. **MCP Apps** — render the dashboard in a client that supports Apps; check what a client without Apps support sees.
10. **Events** — subscribe to `ticket.created`; check webhook signature verification and deduplication by `eventId`.
11. **Custom extension** — show `com.techmiristan/audit` tools appear only when advertised (`clients/probe.py`) and are invisible to the standard Inspector or Claude.
12. **Tracing** — one span tree from the client → Caddy → server → SQLite in Jaeger via `traceparent` in `_meta`.
13. **Security** — prompt-injection text inside a resource or skill; oversized `$ref` schemas; mismatched headers. Record how each layer reacts.

---

## 7. Definition of done for any change

- Tests pass (`uv run pytest`, `npm test`), and `docker compose up` starts cleanly.
- `server/discover` output is updated in the server's README.
- An experiment log is added or updated when behaviour changed.
- No secrets in the diff, and no new public ports.
- If the change belongs to an intent, its `Status:` is updated, and plan.md still matches what was built.

## 8. References

- Spec 2026-07-28: https://modelcontextprotocol.io/specification/2026-07-28
- Changelog: https://modelcontextprotocol.io/specification/2026-07-28/changelog
- Extensions + client matrix: https://modelcontextprotocol.io/extensions , https://modelcontextprotocol.io/extensions/client-matrix
- Python SDK v2: https://py.sdk.modelcontextprotocol.io/v2/
- Inspector docs: https://modelcontextprotocol.io/docs/2026-07-28/tools/inspector/web