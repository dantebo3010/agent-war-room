# agent-war-room configuration.
#   cp config.example.sh config.sh     then edit config.sh (it is gitignored).
# Plain shell variables only (works in zsh and bash). Every script loads config.sh if it
# exists, otherwise these defaults. Environment variables of the same name override both.

# --- Paths -----------------------------------------------------------------
AWR_REPO="${AWR_REPO:-$HOME/Projects/my-project}"   # the git repo your builders work in
# AWR_HOME = this folder (scripts, TODAY-PLAN.md, state, logs). Leave unset to use the repo folder you cloned.
# AWR_HOME="$HOME/agent-war-room"
WARROOM_LOG="${WARROOM_LOG:-${AWR_HOME:-$AWR_DIR}/warroom/WARROOM.log}"   # the shared chat log (plain text)

# --- Names shown in the war-room log ------------------------------------------
OWNER_LABEL="BOSS"            # you, when you type in the war room
ORCH_NAME="Antigravity"       # orchestrator label
BUILDER_NAME="Claude"         # builder label
LEAD_NAME="Lead"              # optional third voice (a human-run or spare agent)
WATCHDOG_NAME="Watchdog"
QUICK_NAME="Quick reply"
# An owner line counts as answered when a LATER line starts with one of these names:
REPLY_AGENTS="${ORCH_NAME}|${BUILDER_NAME}|${LEAD_NAME}|${QUICK_NAME}"

# --- Models -------------------------------------------------------------------
BUILDER_MODEL="sonnet"                  # `claude --model`: builder (fresh, capped runs)
BUILDER_MODEL_ID="claude-sonnet-5-5"    # full id, used when the job goes through the T3 server
PLANNER_MODEL="opus"                    # read-only planner; plans only
ORCH_MODEL="your-orchestrator-model"    # `agy --model` for the orchestrator (see `agy --help`)
CHEAP_MODEL="your-cheap-model"          # `agy --model` for log reading, quick replies, digests
AGY_CMD="agy"                           # Antigravity CLI binary

# --- Team presets and fallback builder ---------------------------------------
# setup.sh stores the selected preset in ~/.awr/active-preset. With no preset,
# routing stays Claude-only, exactly as before.
AWR_KEYS_DIR="${AWR_KEYS_DIR:-$HOME/.awr}"
FALLBACK_ONLY=0                         # 1 = every builder job uses model-fallback-job.sh
FALLBACK_ON_CLAUDE_RESTING=0            # 1 = use it when $AWR_HOME/CLAUDE_RESTING exists
FALLBACK_TIERS="oc-free nvidia or-free cloudflare gemini-lite go or-paid gemini-extra kimi"
FALLBACK_WT_ROOT="${FALLBACK_WT_ROOT:-$HOME/.awr/worktrees}"
FALLBACK_ATTEMPT_SECS="${FALLBACK_ATTEMPT_SECS:-2700}"
FALLBACK_ERROR_SECS="${FALLBACK_ERROR_SECS:-300}"
FALLBACK_SILENT_SECS="${FALLBACK_SILENT_SECS:-600}"
# Lane cap in model-fallback-job.sh: at most FALLBACK_MAX_LIVE jobs at once, and starts at least
# FALLBACK_MIN_GAP seconds apart, checked under a lock before a worktree is made. 0 turns a limit off.
FALLBACK_MAX_LIVE="${FALLBACK_MAX_LIVE:-2}"
FALLBACK_MIN_GAP="${FALLBACK_MIN_GAP:-60}"
FALLBACK_RECORD_KEEP_SECS="${FALLBACK_RECORD_KEEP_SECS:-86400}"   # prune records of ended jobs after this long
FALLBACK_OC_FREE_MODELS="opencode/deepseek-v4.1-flash-free opencode/glm-5.3-flash-free"
# Job kinds (model-fallback-job.sh 4th argument, or auto from the branch name): lead, build, review, light.
# Optional per-kind NVIDIA order (empty = use FALLBACK_NVIDIA_MODELS). Tiers listed in FALLBACK_HEAVY_SKIP_TIERS
# are skipped for every kind except light, e.g. "oc-free gemini-lite" so complex jobs never drop to a flash-only tier.
FALLBACK_NVIDIA_MODELS_REVIEW=""        # e.g. a different model first, so the reviewer is not the builder
FALLBACK_NVIDIA_MODELS_LIGHT=""         # e.g. a small fast model first for docs/test/status jobs
FALLBACK_HEAVY_SKIP_TIERS=""
FALLBACK_NVIDIA_MODELS="nvidia/moonshotai/kimi-k3.1-pro nvidia/mistralai/mistral-large-4-1t-a52b nvidia/minimaxai/minimax-m3.1-flash nvidia/nvidia/nemotron-3-ultra-550b-a55b"
FALLBACK_OR_FREE_MODELS="openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"
FALLBACK_CF_MODELS="cloudflare-workers-ai/@cf/zai-org/glm-4.7-flash cloudflare-workers-ai/@cf/google/gemma-4-26b-a4b-it cloudflare-workers-ai/@cf/openai/gpt-oss-120b"
FALLBACK_GEMINI_MODELS="gemini-3.5-flash-lite gemini-3.1-flash-lite"
FALLBACK_GO_MODELS="opencode-go/glm-5.3 opencode-go/deepseek-v4.1-flash"
FALLBACK_OR_PAID_MODELS="openrouter/~deepseek/deepseek-v4-flash-latest"
FALLBACK_GEMINI_EXTRA_MODELS="gemini-3.6-flash gemini-3.8-flash gemini-3.7-flash gemini-3-flash-preview gemini-3.1-pro-preview"
OPENCODE_CMD="${OPENCODE_CMD:-opencode}"
GEMINI_CMD="${GEMINI_CMD:-gemini}"
COPILOT_CMD="${COPILOT_CMD:-copilot}"
KIMI_CMD="${KIMI_CMD:-kimi}"

# --- Turn caps ----------------------------------------------------------------
BUILDER_MAX_TURNS=60          # Sonnet builder cap
BUILDER_STOP_NEAR=45          # told to stop and leave a handoff note near this many turns
PLANNER_MAX_TURNS=20          # Opus planner cap

# --- Watchdog -----------------------------------------------------------------
AGY_STALE="${AGY_STALE:-1800}"                # orchestrator "frozen" = alive but no output for 30 min
CLAUDE_STALE="${CLAUDE_STALE:-2700}"             # builder job "frozen" = no file changes for 45 min
BOSS_WAIT="${BOSS_WAIT:-120}"                 # seconds an owner message waits before a quick reply is sent
CHECK_EVERY="${CHECK_EVERY:-300}"               # seconds between orchestrator / builder health checks
MAX_RELAUNCH="${MAX_RELAUNCH:-8}"                # max orchestrator relaunches per day
QUOTA_PAUSE="${QUOTA_PAUSE:-1800}"              # wait this long after a quota message before relaunching

# --- Auto-unstick (watchdog.sh) ---------------------------------------------------
# 1) A test/build run started by a builder job that runs longer than STUCK_TEST_SECS is stopped (only that process; the job carries on).
STUCK_TEST_SECS="${STUCK_TEST_SECS:-900}"           # 15 min. A planned longer run: put a line in LONG_RUN_OK  ("<branch-or-text> <minutes>", see README)
[ -n "${STUCK_TEST_REGEX:-}" ] || STUCK_TEST_REGEX='/target/.*/deps/[^/ ]+-[0-9a-f]{16}( |$)|(^|/)(pytest|jest|vitest)( |$)|(^| |/)(cargo|npm|yarn|pnpm|make|gradle|ctest) (test|build)( |$)'
# 2) A LEAD job (branch starts with LEAD_PREFIX) with no file changes for CLAUDE_STALE seconds (45 min) and nothing running under it is ended.
#    Switch off: touch FROZEN_KILL_OFF in the war-room folder.
LEAD_PREFIX="${LEAD_PREFIX:-lead/}"

# --- Lead loop (claude-lead.sh, run every minute by watchdog.sh) --------------------
LEAD_MAX_DAY="${LEAD_MAX_DAY:-100}"              # at most this many lead jobs started per day
LEAD_MIN_GAP="${LEAD_MIN_GAP:-60}"               # seconds between two starts (an owner message skips only the gap)
LEAD_PAUSE_SECS="${LEAD_PAUSE_SECS:-3600}"          # no new lead jobs for this long after a usage-limit message from the builder
LEAD_MIN_FREE_GB="${LEAD_MIN_FREE_GB:-8}"            # no new job below this much free disk
LEAD_PROMPT="${LEAD_PROMPT:-prompts/lead-job.md}"   # the prompt a lead job starts with (you write it; see prompts/lead-job.example.md)
# Pause by hand: touch LEAD_OFF in the war-room folder (resume: rm it).

# --- Direct answers to the owner (quick-reply.sh) ------------------------------------
# A command that reads a prompt on stdin and prints an answer: any cheap model. Default = gemini-ask.sh (Gemini API).
ASK_CMD="${ASK_CMD:-gemini-ask.sh}"
GEMINI_MODEL="${GEMINI_MODEL:-gemini-flash-lite-latest}"
GEMINI_KEY_FILE="${GEMINI_KEY_FILE:-$HOME/.awr/gemini-key}"     # you create this file (one line, the key). It is never in the repo and never printed.

# --- Phone web page (webui/) ----------------------------------------------------------
WEBUI_PORT="${WEBUI_PORT:-8787}"
WEBUI_PASSWORD_FILE="${WEBUI_PASSWORD_FILE:-$HOME/.awr/webui-password}"   # you create this file (one line). If missing, the page runs with NO login (local tests only)
WEBUI_BOOKMARK_URL="${WEBUI_BOOKMARK_URL:-https://warroom-bookmark.YOUR-SUBDOMAIN.workers.dev/update}"   # placeholder: your Cloudflare Worker; leave as is for no bookmark
WEBUI_BOOKMARK_SECRET_FILE="${WEBUI_BOOKMARK_SECRET_FILE:-$HOME/.awr/bookmark-secret}"   # you create this file; the Worker checks it

# --- Night shutdown -----------------------------------------------------------
NIGHT_START="${NIGHT_START:-2255}"              # HHMM. Only acts between NIGHT_START and NIGHT_END
NIGHT_END="${NIGHT_END:-0700}"
QUIET_CHECKS=3                # consecutive quiet checks (10 min apart) before shutdown
QUIET_INITIAL_SLEEP=1200      # grace period after start

# --- Git / T3 -----------------------------------------------------------------
GIT_AUTHOR_NAME_PUBLIC="your-github-handle"   # commit author for agent work
T3_URL="http://127.0.0.1:3773"                # optional headless T3 Code server
T3_WORKTREES="$HOME/.t3/worktrees"            # where T3 puts job worktrees

# --- Job queue (night-queue.sh) -------------------------------------------------
# Prompt files named prompts/job-1.md, job-2.md, ... ; first line "BRANCH: name" optional.
QUEUE_PREFIX="prompts/job-"
QUEUE_JOBS="1 2 3 4"
QUEUE_MAX_HOURS=9

# --- Day helpers (team-helpers.sh) --------------------------------------------
# "branch:prompt-file" pairs, run one at a time between DAY_START and DAY_END (hours).
QUEUE_DAY=""                  # e.g. "feat/one:prompts/job-1.md feat/two:prompts/job-2.md"
DAY_START=7
DAY_END=21
DIGEST_TIME=1830              # HHMM: cheap model writes a plain-English summary of the day
GITHUB_REPO=""                # optional "owner/name" for merged-PR notifications via gh

# --- Hive (hive/, council/, brain/, tell-agent.py) ----------------------------
# These are plain environment variables read by the Python tools. config.sh is a shell file, so to
# use it for them run:  set -a; . ./config.sh; set +a   (or export the ones you need in your shell).
HIVE_HOME="${HIVE_HOME:-${AWR_HOME:-$AWR_DIR}}"            # where memory/, council/threads/, inbox/ and warroom/ live
HIVE_NAME="${HIVE_NAME:-}"                     # your own agent name for `hive say` / `tell-agent.py` (CLAUDE, OPENCODE, ...)
HIVE_PR_REPOS="${HIVE_PR_REPOS:-}"             # "owner/name owner/name": repos `hive brief` lists open PRs for (needs gh)
HIVE_MAX_JOBS="${HIVE_MAX_JOBS:-2}"            # squad refuses to start when this many lead jobs already run
HIVE_JOB_REGEX="${HIVE_JOB_REGEX:-worktrees/[^/ ]+/lead-[0-9-]+}"   # how a running lead job shows in `ps`
OPENCODE_DB="${OPENCODE_DB:-$HOME/.local/share/opencode/opencode.db}"   # read-only, for `hive session|watch|tell`
HIVE_TELL_URL=""                               # tell-agent.py: the other agent's https webhook URL (keep it out of git)
HIVE_TELL_KEY_FILE="${HIVE_TELL_KEY_FILE:-$HOME/.awr/hive-tell-key}"   # you create this file: one line, the shared secret
HIVE_TELL_HEADER="${HIVE_TELL_HEADER:-x-hive-signature}"
