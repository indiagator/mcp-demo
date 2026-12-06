# Intent: use atlas-core from the Claude apps (OAuth 2.1)

Author: Prateek (Tech Miristan). Status: parked. Date: 2026-12-06.

## Problem
`atlas-core` works from Claude Code with a static bearer token. The Claude apps (claude.ai web, desktop,
mobile) can't use it: their custom connectors can't send a static `Authorization` header, only OAuth or
no auth. Learners can't try the lab from the apps, and the course has no live demo of 2026-07-28 auth.

## Proposed outcome
Someone adds `atlas-core` as a custom connector in claude.ai, signs in, and runs the basket flow
(`create_basket` → `add_item` → `submit_basket`, including the MRTR confirmation). Claude Code and the CI
smoke test keep working.

## Affected users and systems
Course learners and the owner (demos); `servers/core` auth middleware; a new authorization server;
Caddy (well-known routes); `clients/smoke.py`; SSM parameters; CLAUDE.md §5 (Stage B).

## Constraints
- Spec 2026-07-28 auth: protected-resource metadata, Client ID Metadata Documents (not DCR), RFC 9207
  `iss` validation, credentials bound to their issuer.
- Never a public authless server. An IP allowlist doesn't help: connector traffic comes from Anthropic.
- Near-zero idle cost; ask before creating any AWS resource. 443 only. The 1 GB box has little spare RAM.
- Stateless: any replica validates any token, with no server-side sessions.
- No secrets or account identifiers in the repo; they go in SSM.

## Open questions
- Which authorization server: Amazon Cognito (no RAM on the box, free tier) or a self-hosted lab IdP?
  Which of them supports Client ID Metadata Documents and RFC 9207?
- The URL changes every session (new IP → new sslip.io name). Re-add the connector each session, or pay
  for a stable hostname?
- Validate tokens in the server middleware or in Caddy?
- Apply the same auth to the future `tasks` / `skills` servers at the same time?
