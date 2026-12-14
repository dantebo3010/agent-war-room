#!/bin/bash
# One capped builder job that walks the ordered model tiers in FALLBACK_TIERS
# until a model finishes the job (or leaves git changes). Keys live in
# AWR_KEYS_DIR (default ~/.awr) and are never printed. Every attempt has a time
# cap; a quota loop or a silent attempt with no file changes is stopped.
# Usage: ./model-fallback-job.sh <branch-name> <prompt-file> [base, default origin/main] [auto|lead|build|review|light]
# Job kind (4th argument, default auto = from the branch name: lead/* lead, *review* review,
# docs/ doc/ test/ status/ triage/ light, anything else build). The kind picks the NVIDIA model
# order (FALLBACK_NVIDIA_MODELS_REVIEW / _LIGHT, if set) and, for every kind except light, skips
# the tiers in FALLBACK_HEAVY_SKIP_TIERS so a complex job never drops to a flash-only tier.
set -uo pipefail
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"

BRANCH="${1:-}"; PROMPT="${2:-}"; BASE="${3:-origin/main}"; JOB_KIND="${4:-auto}"
case "$BRANCH" in ""|-h|--help) sed -n '2,12p' "$0"; exit 0 ;; esac
[ -f "$PROMPT" ] || { echo "no prompt file: $PROMPT" >&2; exit 1; }
if [ "$JOB_KIND" = "auto" ]; then
  case "$BRANCH" in
    lead/*) JOB_KIND=lead ;;
    *review*) JOB_KIND=review ;;
    docs/*|doc/*|test/*|status/*|triage/*) JOB_KIND=light ;;
    *) JOB_KIND=build ;;
  esac
fi
case "$JOB_KIND" in lead|build|review|light) ;; *) echo "unknown job kind: $JOB_KIND" >&2; exit 1 ;; esac
[ -n "${AWR_REPO:-}" ] && [ -d "$AWR_REPO" ] || { echo "set AWR_REPO to the git repo builders work in" >&2; exit 1; }

KEYS="${AWR_KEYS_DIR:-$HOME/.awr}"
WT_ROOT="${FALLBACK_WT_ROOT:-$HOME/.awr/worktrees}"
ATTEMPT_MAX="${FALLBACK_ATTEMPT_SECS:-2700}"
ERROR_MAX="${FALLBACK_ERROR_SECS:-300}"
SILENT_MAX="${FALLBACK_SILENT_SECS:-600}"
LOG="$AWR_HOME/logs/fallback-jobs.log"
mkdir -p "$AWR_HOME/logs" "$WT_ROOT"
say() { local line; line="$(date '+%F %H:%M') $*"; echo "$line"; echo "$line" >> "$LOG" 2>/dev/null || true; }

key_of() { tr -d '[:space:]' < "$KEYS/$1" 2>/dev/null; }
have_key() { [ -s "$KEYS/$1" ]; }
have_bin() { command -v "$1" >/dev/null 2>&1; }

tier_models() {
  local var=""
  case "$1" in
    oc-free) var=FALLBACK_OC_FREE_MODELS ;;
    nvidia) var=FALLBACK_NVIDIA_MODELS
            case "$JOB_KIND" in
              review) [ -n "${FALLBACK_NVIDIA_MODELS_REVIEW:-}" ] && var=FALLBACK_NVIDIA_MODELS_REVIEW ;;
              light) [ -n "${FALLBACK_NVIDIA_MODELS_LIGHT:-}" ] && var=FALLBACK_NVIDIA_MODELS_LIGHT ;;
            esac ;;
    or-free) var=FALLBACK_OR_FREE_MODELS ;;
    cloudflare) var=FALLBACK_CF_MODELS ;;
    gemini-lite) var=FALLBACK_GEMINI_MODELS ;;
    go) var=FALLBACK_GO_MODELS ;;
    or-paid) var=FALLBACK_OR_PAID_MODELS ;;
    gemini-extra) var=FALLBACK_GEMINI_EXTRA_MODELS ;;
    kimi) var=FALLBACK_KIMI_MODELS ;;
    copilot) var=FALLBACK_COPILOT_MODELS ;;
    *) return 0 ;;
  esac
  local list="${!var:-}"
  case "$1" in kimi) [ -n "$list" ] || list="kimi" ;; copilot) [ -n "$list" ] || list="copilot" ;; esac
  printf '%s\n' "$list"
}

tier_ready() {
  case "$1" in
    oc-free|go|nvidia|or-free|or-paid|cloudflare) have_bin "${OPENCODE_CMD:-opencode}" || return 1 ;;
    gemini-lite|gemini-extra) have_bin "${GEMINI_CMD:-gemini}" || return 1 ;;
    kimi) have_bin "${KIMI_CMD:-kimi}" || return 1 ;;
    copilot) have_bin "${COPILOT_CMD:-copilot}" || return 1 ;;
    *) return 1 ;;
  esac
  case "$1" in
    oc-free|go) have_key opencode-key ;;
    nvidia) have_key nvidia-key ;;
    or-free|or-paid) have_key openrouter-key ;;
    cloudflare) have_key cloudflare-key && have_key cloudflare-account-id ;;
    gemini-lite|gemini-extra) have_key gemini-key ;;
    kimi|copilot) return 0 ;;
    *) return 1 ;;
  esac
}

export_keys() {
  case "$1" in
    oc-free|go) export OPENCODE_API_KEY="$(key_of opencode-key)" ;;
    nvidia) export NVIDIA_API_KEY="$(key_of nvidia-key)" ;;
    or-free|or-paid) export OPENROUTER_API_KEY="$(key_of openrouter-key)" ;;
    cloudflare) export CLOUDFLARE_API_KEY="$(key_of cloudflare-key)"
                export CLOUDFLARE_ACCOUNT_ID="$(key_of cloudflare-account-id)" ;;
  esac
}

# Provider tiers that speak OpenAI-style model ids run through OpenCode, so the
# opencode binary is needed for them too. The key is passed by environment only.
run_attempt() {
  local tier="$1" model="$2" out="$3"
  case "$tier" in
    oc-free|go|nvidia|or-free|or-paid|cloudflare)
      ( export_keys "$tier"; cd "$WT" && "${OPENCODE_CMD:-opencode}" run --model "$model" ) <"$PROMPT_ALL" >>"$out" 2>&1 ;;
    gemini-lite|gemini-extra)
      ( cd "$WT" && "${GEMINI_CMD:-gemini}" -m "$model" ) <"$PROMPT_ALL" >>"$out" 2>&1 ;;
    kimi) ( cd "$WT" && "${KIMI_CMD:-kimi}" ) <"$PROMPT_ALL" >>"$out" 2>&1 ;;
    copilot) ( cd "$WT" && "${COPILOT_CMD:-copilot}" -p ) <"$PROMPT_ALL" >>"$out" 2>&1 ;;
    *) return 127 ;;
  esac
}

kill_tree() {
  local p="$1"
  pkill -TERM -P "$p" 2>/dev/null || true; kill -TERM "$p" 2>/dev/null || true
  sleep 1
  pkill -KILL -P "$p" 2>/dev/null || true; kill -KILL "$p" 2>/dev/null || true
}

status_count() { git -C "$WT" status --porcelain 2>/dev/null | wc -l | tr -d ' '; }
head_of() { git -C "$WT" rev-parse HEAD 2>/dev/null || true; }
changed_since() {
  local base="$1" bstat="$2" now cur
  now="$(head_of)"; [ -n "$now" ] && [ "$now" != "$base" ] && return 0
  cur="$(status_count)"; [ "${cur:-0}" -gt "${bstat:-0}" ] && return 0
  return 1
}
last_error() { tail -c 800 "$1" 2>/dev/null | grep -Eqi '429|503|quota|rate limit'; }

# --- worktree ---------------------------------------------------------------
safe="$(printf '%s' "$BRANCH" | tr -c 'A-Za-z0-9._-' '-')"
WT="$WT_ROOT/$safe"
if [ ! -e "$WT" ]; then
  if ! git -C "$AWR_REPO" rev-parse --verify --quiet "$BASE" >/dev/null 2>&1; then
    BASE="$(git -C "$AWR_REPO" rev-parse HEAD 2>/dev/null || true)"
  fi
  if git -C "$AWR_REPO" show-ref --verify --quiet "refs/heads/$BRANCH"; then
    git -C "$AWR_REPO" worktree add "$WT" "$BRANCH" >>"$LOG" 2>&1 || { echo "could not create worktree $WT" >&2; exit 1; }
  else
    git -C "$AWR_REPO" worktree add -b "$BRANCH" "$WT" "$BASE" >>"$LOG" 2>&1 || { echo "could not create worktree $WT" >&2; exit 1; }
  fi
fi

PROMPT_ALL="$AWR_HOME/logs/fallback-prompt-$safe.md"
{
  echo "Fresh session, model from the active team's fallback tiers. One small job only."
  echo "Stop near ${BUILDER_STOP_NEAR:-45} turns and leave a handoff note (goal, branch, done, next, test command) on the PR and in $AWR_HOME/inbox/."
  echo "Commit as ${GIT_AUTHOR_NAME_PUBLIC:-your-github-handle}, no bot or co-author trailers, target main, never force-push main. You never orchestrate other agents."
  echo
  cat "$PROMPT"
} > "$PROMPT_ALL"

say "job $BRANCH ($JOB_KIND): tiers [${FALLBACK_TIERS:-}]"
TRIED=0
for tier in ${FALLBACK_TIERS:-}; do
  [ -n "$tier" ] || continue
  if [ "$JOB_KIND" != light ] && [[ " ${FALLBACK_HEAVY_SKIP_TIERS:-} " == *" $tier "* ]]; then
    say "$tier: skipped (not used for $JOB_KIND jobs)"
    continue
  fi
  if ! tier_ready "$tier"; then
    say "$tier: skipped (missing key or tool)"
    continue
  fi
  while IFS= read -r model; do
    [ -n "$model" ] || continue
    TRIED=$((TRIED + 1))
    out="$AWR_HOME/logs/fallback-$(echo "$safe-$tier-$model" | tr -c 'A-Za-z0-9._-' '-').log"
    : > "$out"
    base_head="$(head_of)"; base_stat="$(status_count)"
    say "$tier/$model: trying"
    run_attempt "$tier" "$model" "$out" &
    pid=$!
    start="$(date +%s)"; err_secs=0; reason=""
    while kill -0 "$pid" 2>/dev/null; do
      sleep 5
      now="$(date +%s)"; elapsed=$((now - start))
      if [ "$elapsed" -ge "$ATTEMPT_MAX" ]; then kill_tree "$pid"; reason="time cap"; break; fi
      if last_error "$out"; then
        err_secs=$((err_secs + 5))
      else
        err_secs=0
      fi
      if [ "$err_secs" -ge "$ERROR_MAX" ] && ! changed_since "$base_head" "$base_stat"; then
        kill_tree "$pid"; reason="quota loop with no changes"; break
      fi
      mtime="$(stat -c %Y "$out" 2>/dev/null || stat -f %m "$out" 2>/dev/null || echo "$now")"   # GNU, then BSD/macOS
      if [ $((now - mtime)) -ge "$SILENT_MAX" ] && ! changed_since "$base_head" "$base_stat"; then
        kill_tree "$pid"; reason="silent with no changes"; break
      fi
    done
    wait "$pid" 2>/dev/null; rc=$?
    if changed_since "$base_head" "$base_stat"; then
      say "$tier/$model: done (left git changes)"
      echo "$(date '+%F %H:%M') fallback-ok $tier/$model $BRANCH $PROMPT" >> "$LOG"
      echo "$tier/$model"
      exit 0
    elif [ -n "$reason" ]; then
      say "$tier/$model: stopped ($reason)"
    elif [ "$rc" = 0 ] && ! last_error "$out"; then
      say "$tier/$model: done"
      echo "$(date '+%F %H:%M') fallback-ok $tier/$model $BRANCH $PROMPT" >> "$LOG"
      echo "$tier/$model"
      exit 0
    else
      say "$tier/$model: failed (exit $rc)"
    fi
  done < <(tier_models "$tier")
done

[ "$TRIED" -gt 0 ] || { say "no ready tier. Add a key in $KEYS."; exit 1; }
say "every tier failed for $BRANCH"
exit 1
