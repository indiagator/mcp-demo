# intent/ — where work starts (AI-native SDLC)

This repo follows Anthropic's **AI-native SDLC playbook** (Claude Academy:
https://academy.claude.com/courses/ai-native-sdlc-playbook). Work moves through six non-linear stages:
**Plan → Design → Build → Test → Deploy → Maintain**. Each piece of work gets a folder here, and its files
record what was asked for, what was decided, and how it will be built:

```
intent/NNN-short-name/
├── intent.md   # Plan:   what is wanted, why, under which constraints (short, ~10–20 lines)
├── spec.md     # Design: requirements R1..Rn, design, how each constraint is met, areas of concern
└── plan.md     # Build:  approved plan-mode plan: files that change, order of work, risks, proof
```

## Stages in this repo

| Stage | Play(s) | Here |
|-------|---------|------|
| 1 Plan | Capture as intent.md | `intent/NNN-*/intent.md` from [`TEMPLATE.md`](TEMPLATE.md) |
| 2 Design | Requirements and design (one session, constrained by skills) | `spec.md` next to the intent |
| 3 Build | Plan mode first · CLAUDE.md · skills · parallel sessions/subagents | `plan.md`; [`CLAUDE.md`](../CLAUDE.md); `.claude/skills/` (none yet) |
| 4 Test | Give Claude a feedback loop · continuous evals in CI | `uv run pytest`, `clients/smoke.py`; evals: not yet |
| 5 Deploy | AI in the PR review loop · hooks as approval gates · CI/CD | `/code-review`, `.claude/settings.json` hooks, `.github/workflows/ci.yml` |
| 6 Maintain | Closing the loop on metrics | smoke failures / experiment findings become a new `intent.md` |

## Gates (a human makes each call; the owner is Prateek)

1. **Intent accepted.** Owner accepts or rejects the intent.md (`Status: draft` → `accepted`, or the folder is deleted).
   Only an accepted intent goes to Design.
2. **Spec approved.** Owner reviews spec.md and resolves its areas of concern (`Status: approved`).
   Only an approved spec goes to plan mode.
3. **Plan approved.** The approved plan-mode plan is committed as plan.md before any code changes.
   If the build departs from the plan, update plan.md in the same commit.

`Status:` in intent.md runs: `draft` → `accepted` → `designed` → `planned` → `building` → `shipped`
(or `parked` / `rejected`).

## Index

| ID | Intent | Status |
|----|--------|--------|
| [001](001-oauth-claude-apps/intent.md) | Use atlas-core from the Claude apps (OAuth 2.1) | parked |
| [002](002-actionable-tool-errors/intent.md) | Tool errors tell the model what went wrong | parked |
