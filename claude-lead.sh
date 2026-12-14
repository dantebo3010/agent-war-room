#!/bin/zsh
# Builder-as-lead loop. Run every minute by watchdog.sh. Starts ONE capped builder job (claude-job.sh) when no lead job is running.
# Never opens an interactive CLI. Every limit below is a setting in config.sh (defaults in config.example.sh):
#   LEAD_MAX_DAY=100       at most this many starts per day
#   LEAD_MIN_GAP=60        seconds between two starts
#   LEAD_PAUSE_SECS=3600   pause after the builder prints a usage-limit message
#   NIGHT_START/NIGHT_END  no starts in the night window (default 22:55-07:00)
#   LEAD_MIN_FREE_GB=8     no start when the disk has less free space
# Pause by hand: touch LEAD_OFF in the war-room folder (resume: rm it).
# LEAD_BOSS_KICK=1 (set by watchdog.sh when the owner waited for a reply) skips ONLY the gap. Every other limit and the
#   "a lead job already runs" test still apply. If .watchdog-state/boss-priority exists (kick or not), a COPY of the lead prompt
#   gets a "PRIORITY: the owner asked: ..." note on top (the real prompt file is never edited) and the file is removed once a job
#   really started with it.
# Env LEAD_DRY_RUN=1 prints what it would do (tests). STATE_DIR / WATCHDOG_LOG / LEAD_PROMPT override paths (tests).
source "${0:A:h}/agent-activity.sh"
cd "$AWR_DIR"
ST=${STATE_DIR:-$AWR_DIR/.watchdog-state}; LOG=${WATCHDOG_LOG:-$AWR_HOME/logs/watchdog.log}
MAX_DAY=$LEAD_MAX_DAY; MIN_GAP=$LEAD_MIN_GAP; PAUSE_SECS=$LEAD_PAUSE_SECS; MIN_FREE_GB=$LEAD_MIN_FREE_GB
PROMPT=$LEAD_PROMPT; [[ $PROMPT == /* ]] || PROMPT=$AWR_DIR/$PROMPT
SIDE_JOB_REGEX=${SIDE_JOB_REGEX:-webui}     # builder jobs whose branch/prompt/log matches this never block a lead job
mkdir -p $ST; touch $ST/lead-starts.log
say() { echo "$(date '+%Y-%m-%d %H:%M')  lead: $*" >> $LOG; [[ -n $LEAD_DRY_RUN ]] && echo "lead: $*"; }
night() { local hm=$((10#$(date +%H%M))); (( hm >= 10#$NIGHT_START || hm < 10#$NIGHT_END )); }
once_per() { # key seconds -> true if not said in that many seconds
  local f=$ST/lead-said-$1; [[ -f $f ]] && (( $(now) - $(mtime $f) < $2 )) && return 1; touch $f; return 0; }

[[ -e $AWR_HOME/LEAD_OFF ]] && exit 0
night && exit 0

# --- usage-limit watch on the newest lead job ---
last=$(tail -1 $ST/lead-starts.log)   # "YYYY-MM-DD HH:MM epoch id branch"
if [[ -n $last ]]; then
  lt=${${=last}[3]}; lid=${${=last}[4]}
  if (( $(now) - lt < 14400 )) && ! grep -qxF "$lid" $ST/lead-limit-noted 2>/dev/null; then
    if [[ $lid == fallback:* ]]; then tailtxt=$(tail -c 1500 ${lid#fallback:} 2>/dev/null); else tailtxt=$($AWR_DIR/claude-job.sh show $lid 2>/dev/null | tail -c 1500); fi
    if print -r -- "$tailtxt" | grep -qiE "usage limit|hit your .*limit|limit will reset|out of (extra )?usage|weekly limit|5-hour limit"; then
      echo "$lid" >> $ST/lead-limit-noted; echo $(( $(now) + PAUSE_SECS )) > $ST/lead-pause-until
      say "usage-limit message seen in job $lid, pausing lead jobs for $((PAUSE_SECS/60)) min"
      [[ -n $LEAD_DRY_RUN ]] || $AWR_DIR/warroom/post.sh "$WATCHDOG_NAME" "${BUILDER_NAME} hit a usage limit message, so I will not start new lead jobs for $((PAUSE_SECS/60)) minutes."
    fi
  fi
fi
[[ -f $ST/lead-pause-until ]] && (( $(now) < $(cat $ST/lead-pause-until) )) && exit 0

# --- caps ---
n=$(grep -c "^$(date +%F) " $ST/lead-starts.log); n=${n:-0}
if (( n >= MAX_DAY )); then once_per cap 43200 && say "daily cap of $MAX_DAY lead jobs reached, waiting for tomorrow"; exit 0; fi
[[ -n $last && -z $LEAD_BOSS_KICK ]] && (( $(now) - ${${=last}[3]} < MIN_GAP )) && exit 0
free=$(df -k $HOME | awk 'NR==2{printf "%d", $4/1048576}')
if (( free < MIN_FREE_GB )); then once_per disk 3600 && say "only ${free} GB free (< $MIN_FREE_GB), not starting a lead job"; exit 0; fi

# --- is a builder job already running? (side jobs do not count) ---
if claude_status | grep -vE " ($SIDE_JOB_REGEX)" | grep -q ' working '; then exit 0; fi
side_job() { # $1 pid -> true if it is a side job
  local cwd files
  cwd=$(lsof -a -p $1 -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')
  files=$(lsof -a -p $1 -Fn 2>/dev/null | sed -n 's/^n//p' | grep -E "^$AWR_HOME/(prompts/|logs/claude-)")
  [[ $cwd =~ $SIDE_JOB_REGEX ]] && return 0
  print -r -- "$files" | grep -qE "$SIDE_JOB_REGEX" && return 0
  return 1
}
lead_claude_p_running() {
  local p cmd
  for p in $(pgrep -x claude); do
    cmd=$(ps -o command= -p $p | head -1)
    [[ $cmd == "claude -p"* ]] || continue
    side_job $p && continue
    return 0
  done
  return 1
}
if lead_claude_p_running; then exit 0; fi
# A `hive squad` round started outside a lead job holds a slot file (its pid) while it runs.
if [[ -s $ST/squad-slot ]] && kill -0 $(<$ST/squad-slot) 2>/dev/null; then say "a hive squad round is running, waiting"; exit 0; fi

# --- start ONE capped builder lead job ---
[[ -f $PROMPT ]] || { once_per noprompt 3600 && say "no lead prompt file at $PROMPT (see prompts/lead-job.example.md), not starting"; exit 0; }
br="${LEAD_PREFIX}$(date +%Y%m%d-%H%M)"
prompt=$PROMPT; kickfile=""; usedprio=""
if [[ -s $ST/boss-priority ]]; then
  asks=$(head -c 1200 $ST/boss-priority | awk '{printf "%s\"%s\"", (NR>1?"; ":""), $0}' | sed "s#$HOME#~#g")
  note="PRIORITY: the owner asked: $asks. Handle these first and answer them in the war room."; usedprio=1
  if [[ -n $LEAD_DRY_RUN ]]; then say "priority note would be: $note"
  else kickfile=$ST/lead-prompt-kick-$$.md; { print -r -- "$note"; echo; cat $PROMPT; } > $kickfile; prompt=$kickfile; fi
fi
if [[ -n $LEAD_DRY_RUN ]]; then say "would start $br ($((n+1)) of $MAX_DAY today)${LEAD_BOSS_KICK:+ [owner kick: gap ignored]}"; exit 0; fi
out=$($AWR_DIR/claude-job.sh $br $prompt 2>>$LOG | tail -1)
[[ -n $kickfile ]] && rm -f $kickfile
[[ -n $usedprio && -n $out ]] && rm -f $ST/boss-priority
if [[ -z $out ]]; then say "claude-job.sh gave no job id, not counted"; exit 1; fi
[[ $out == "fallback: "* ]] && out="fallback:${out#fallback: }"
echo "$(date '+%F %H:%M') $(now) $out $br" >> $ST/lead-starts.log
say "started lead job $out on branch $br ($((n+1)) of $MAX_DAY today)${LEAD_BOSS_KICK:+ [owner kick]}"
