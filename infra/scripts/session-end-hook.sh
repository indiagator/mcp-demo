#!/bin/bash
# Claude Code SessionEnd hook (wired in .claude/settings.json): take the lab down when a session ends.
#
# Reads the hook payload on stdin. Skips `clear` and `resume`, which end one conversation but keep
# Claude Code (and the lab session) going. Detaches `make down`, because Claude Code does not wait for
# a slow hook on exit; the log is in ${TMPDIR:-/tmp}/mcp-demo-session-end.log.
#
# Test without touching AWS:  echo '{"reason":"prompt_input_exit"}' | LAB_HOOK_DRY_RUN=1 infra/scripts/session-end-hook.sh
set -euo pipefail

reason=$(jq -r '.reason // "other"' 2>/dev/null || echo other)
case "$reason" in
  clear|resume) echo "session-end hook: reason=$reason, lab left running"; exit 0 ;;
esac

root="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
log="${TMPDIR:-/tmp}/mcp-demo-session-end.log"
cmd=(make -C "$root" down)
[ "${LAB_HOOK_DRY_RUN:-}" = 1 ] && cmd=(echo "[dry run] would run:" "${cmd[@]}")

{ echo "== $(date -Is) session end (reason=$reason)"; } >>"$log"
nohup "${cmd[@]}" >>"$log" 2>&1 </dev/null &
disown
echo "session-end hook: reason=$reason, 'make down' started (log: $log)"
