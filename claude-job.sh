#!/bin/bash
# Start ONE builder job: fresh session, pinned builder model (Sonnet), own worktree, hard turn cap.
# Goes through the optional headless T3 server when it is up; otherwise falls back to `claude -p`.
# Usage:  ./claude-job.sh <branch-name> <prompt-file> [base, default origin/main]
# Watch:  ./claude-job.sh show <thread-id>      List: ./claude-job.sh list
set -euo pipefail
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
T=$(ls -d "$HOME"/.t3/runtime/versions/*/t3 2>/dev/null | sort -V | tail -1 || true)
LOG="$AWR_HOME/logs/claude-jobs.log"
case "${1:-}" in
  show)
    [ -n "${2:-}" ] || { echo "usage: claude-job.sh show <thread-id>" >&2; exit 1; }
    [ -n "$T" ] || { echo "show requires T3 Code" >&2; exit 1; }
    exec "$T" thread show "$2" ;;
  list) [ -n "$T" ] || exit 0; exec "$T" thread list --project "$AWR_REPO" ;;
  ""|-h|--help) sed -n '2,5p' "$0"; exit 0 ;;
esac
BRANCH="$1"; PROMPT="${2:-}"; BASE="${3:-origin/main}"
[ -n "$PROMPT" ] || { sed -n '4p' "$0" >&2; exit 1; }
[ -f "$PROMPT" ] || { echo "no prompt file: $PROMPT" >&2; exit 1; }
# Optional team routing: every job, or only while Claude rests.
if [ "${FALLBACK_ONLY:-0}" = 1 ] || { [ "${FALLBACK_ON_CLAUDE_RESTING:-0}" = 1 ] && [ -f "$AWR_HOME/CLAUDE_RESTING" ]; }; then
  exec "$(cd "$(dirname "$0")" && pwd)/model-fallback-job.sh" "$BRANCH" "$PROMPT" "$BASE"
fi
HEADER="Fresh session, model ${BUILDER_MODEL}. One small job only. Stop near ${BUILDER_STOP_NEAR} turns and leave a handoff note (goal, branch, done, next, test command) on the PR and in $AWR_HOME/inbox/. Commit as ${GIT_AUTHOR_NAME_PUBLIC}, no bot or co-author trailers, target main, never force-push main. You never orchestrate other agents."
if [ -n "$T" ] && curl -s -o /dev/null --max-time 3 "$T3_URL"; then
  ID=$( { echo "$HEADER"; echo; cat "$PROMPT"; } | "$T" thread start "$AWR_REPO" --provider claudeAgent --model "$BUILDER_MODEL_ID" --worktree "$BASE" --branch "$BRANCH" --title "$BRANCH" - )
  echo "$(date '+%F %H:%M') t3 $ID $BRANCH $PROMPT" >> "$LOG"; echo "$ID"
else
  [ -d "$AWR_REPO" ] || { echo "AWR_REPO is not a folder: $AWR_REPO" >&2; exit 1; }
  # Fallback: still the builder model, still fresh, still capped.
  L="$AWR_HOME/logs/claude-$(echo "$BRANCH" | tr '/' '-')-$(date +%H%M).log"
  ( cd "$AWR_REPO" && { echo "$HEADER"; echo; cat "$PROMPT"; } | nohup claude -p --model "$BUILDER_MODEL" --dangerously-skip-permissions --max-turns "$BUILDER_MAX_TURNS" > "$L" 2>&1 & )
  echo "$(date '+%F %H:%M') fallback-claude-p $L $BRANCH $PROMPT" >> "$LOG"; echo "fallback: $L"
fi
