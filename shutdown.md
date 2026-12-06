# Session shutdown

Claude Code: run this when the user wraps up the session (e.g. "done for today", "wrap up", "shut down").

1. Mention anything uncommitted (`git status --short`) and ask whether to commit it first. Don't block on it.
2. Take the lab down:
   ```bash
   make down
   ```
   This **terminates** the instance; its 8 GB volume is deleted with it, and the `atlas-core` entry is
   removed from Claude Code. Nothing is billed until the next `make up`. Never just stop the instance.
3. Confirm with `make status`, which should print `down (no instance)`, and tell the user.

Backstops if the session ends without this:
- The `SessionEnd` hook in `.claude/settings.json` runs `infra/scripts/session-end-hook.sh`, which starts
  `make down` in the background when Claude Code exits (not on `/clear` or `/resume`). Log:
  `${TMPDIR:-/tmp}/mcp-demo-session-end.log`.
- The instance terminates itself 8 hours after launch.
