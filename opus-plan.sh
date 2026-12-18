#!/bin/zsh
# Planner: read-only, turn-capped, fresh session. Plans only; the builder (claude-job.sh) executes.
# Usage: ./opus-plan.sh <question-or-goal-file>
source "${0:A:h}/lib.sh"
P="$1"; [[ -f $P ]] || { echo "usage: opus-plan.sh <prompt-file>" >&2; exit 1; }
[[ -d $AWR_REPO ]] || { echo "AWR_REPO is not a folder: $AWR_REPO" >&2; exit 1; }
L="$AWR_HOME/logs/planner-$(date +%Y%m%d-%H%M).log"
H="Fresh session, model ${PLANNER_MODEL}, PLANNER ONLY. Read and plan; never edit code, commit, open PRs or merge. Stay under ${PLANNER_MAX_TURNS} turns. Write each job as a small, self-contained prompt a ${BUILDER_MODEL} builder can run alone (first line 'BRANCH: name', then goal, files, test command). You never orchestrate agents yourself."
( cd "$AWR_REPO" && { echo "$H"; echo; cat "$P"; } | nohup claude -p --model "$PLANNER_MODEL" --dangerously-skip-permissions --max-turns "$PLANNER_MAX_TURNS" > "$L" 2>&1 & )
echo "planner started, log $L"
