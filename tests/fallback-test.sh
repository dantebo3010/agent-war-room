#!/bin/bash
# Tests for the fallback runner with stub binaries. No real API calls. Run: tests/fallback-test.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; AWR="$(dirname "$HERE")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export AWR_KEYS_DIR="$T/keys" AWR_HOME="$T/home" AWR_REPO="$T/repo" FALLBACK_WT_ROOT="$T/wt"
export AWR_CONFIG_FILE="$T/config.sh"
export STATE_DIR="$T/state"   # the lane's state folder, as the other war-room scripts use it
mkdir -p "$AWR_KEYS_DIR" "$AWR_HOME" "$T/bin" "$STATE_DIR"; chmod 700 "$AWR_KEYS_DIR"
export PATH="$T/bin:$PATH" GEMINI_CMD=gemini OPENCODE_CMD=opencode
export FALLBACK_MIN_GAP=0   # no lane gap between the cases below; the lane tests set their own
pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass + 1)); echo "ok   $1"; else fail=$((fail + 1)); echo "FAIL $1"; fi; }

git init -q "$T/repo"; git -C "$T/repo" config user.email t@example.com; git -C "$T/repo" config user.name T
printf 'start\n' > "$T/repo/file.txt"; git -C "$T/repo" add file.txt; git -C "$T/repo" commit -qm start

cat > "$T/bin/opencode" <<'X'
#!/bin/bash
echo "opencode-ran $*" >> "$AWR_HOME/trace"
exit 0
X
cat > "$T/bin/gemini" <<'X'
#!/bin/bash
echo "gemini-ran $*" >> "$AWR_HOME/trace"
echo changed > newfile.txt
echo yes
exit 0
X
chmod +x "$T/bin/opencode" "$T/bin/gemini"
printf 'do a tiny job\n' > "$T/prompt.md"

# Only the Gemini key exists, so oc-free must be skipped quietly.
printf 'g-key\n' > "$AWR_KEYS_DIR/gemini-key"
export FALLBACK_TIERS="oc-free gemini-lite"
out="$("$AWR/model-fallback-job.sh" test/one "$T/prompt.md" HEAD 2>&1)"
rc=$?
ok "runner succeeds on the ready tier" '[[ "$rc" = 0 ]]'
ok "the tier with a missing key is skipped" '[[ "$(cat "$AWR_HOME/trace" 2>/dev/null)" == *gemini-ran* && "$(cat "$AWR_HOME/trace")" != *opencode-ran* ]]'
ok "the chosen tier is reported" '[[ "$out" == *gemini-lite* ]]'
ok "the fallback worktree got the builder change" '[[ -f "$T/wt/test-one/newfile.txt" ]]'

# No keys at all: no attempt should run, and the runner exits non-zero.
rm -f "$AWR_KEYS_DIR/gemini-key"; : > "$AWR_HOME/trace"
export FALLBACK_TIERS="oc-free gemini-lite"
"$AWR/model-fallback-job.sh" test/two "$T/prompt.md" HEAD >/dev/null 2>&1
ok "no ready tier exits non-zero" '[[ $? != 0 ]]'
ok "no stub is called when every key is missing" '[[ ! -s "$AWR_HOME/trace" ]]'

# A tier set to empty is off.
printf 'g-key\n' > "$AWR_KEYS_DIR/gemini-key"
export FALLBACK_TIERS=""
"$AWR/model-fallback-job.sh" test/three "$T/prompt.md" HEAD >/dev/null 2>&1
ok "an empty tier list means no attempt" '[[ $? != 0 ]]'

# Job kinds: a heavy job skips the tiers in FALLBACK_HEAVY_SKIP_TIERS, a light job does not.
printf 'g-key\n' > "$AWR_KEYS_DIR/gemini-key"; : > "$AWR_HOME/trace"
export FALLBACK_TIERS="gemini-lite" FALLBACK_HEAVY_SKIP_TIERS="gemini-lite"
"$AWR/model-fallback-job.sh" feat/heavy "$T/prompt.md" HEAD >/dev/null 2>&1
ok "a build job skips a heavy-skipped tier" '[[ $? != 0 && ! -s "$AWR_HOME/trace" ]]'
out="$("$AWR/model-fallback-job.sh" docs/light "$T/prompt.md" HEAD 2>&1)"
ok "a docs/ (light) job still uses that tier" '[[ "$out" == *gemini-lite* && "$(cat "$AWR_HOME/trace")" == *gemini-ran* ]]'
"$AWR/model-fallback-job.sh" feat/x "$T/prompt.md" HEAD bogus >/dev/null 2>&1
ok "an unknown job kind is refused" '[[ $? != 0 ]]'
unset FALLBACK_HEAVY_SKIP_TIERS

# NVIDIA order per kind: a review job takes FALLBACK_NVIDIA_MODELS_REVIEW.
printf 'n-key\n' > "$AWR_KEYS_DIR/nvidia-key"; : > "$AWR_HOME/trace"
export FALLBACK_TIERS="nvidia" FALLBACK_NVIDIA_MODELS="nvidia/a/build" FALLBACK_NVIDIA_MODELS_REVIEW="nvidia/b/review"
"$AWR/model-fallback-job.sh" feat/code-review "$T/prompt.md" HEAD >/dev/null 2>&1
ok "a review job uses the review model order" '[[ "$(cat "$AWR_HOME/trace")" == *nvidia/b/review* && "$(cat "$AWR_HOME/trace")" != *nvidia/a/build* ]]'

# --- lane cap: at most FALLBACK_MAX_LIVE jobs at once and FALLBACK_MIN_GAP between starts ----
# A running job is a real live process whose command line still shows this script and its branch;
# its record is the same "<pid> <branch>" line a real job writes.
LANE="$STATE_DIR/fallback-lane"
export FALLBACK_TIERS="gemini-lite"
lane() { FALLBACK_MIN_GAP="$1" FALLBACK_MAX_LIVE="$2" "$AWR/model-fallback-job.sh" "$3" "$T/prompt.md" HEAD 2>&1; }

out=$(lane 0 1 test/lane-free); rc=$?
ok "a free lane starts a job" '[[ $rc = 0 && "$out" == *gemini-lite* ]]'
ok "a finished job removes its record" '[[ -z "$(ls "$LANE"/*.record 2>/dev/null)" ]]'
ok "the start time is kept for the gap" '[[ -s "$LANE/last-start" ]]'

out=$(lane 60 1 test/lane-gap); rc=$?
ok "the minimum gap blocks a start right after another" '[[ $rc = 75 && "$out" == *"minimum gap"* && ! -d "$T/wt/test-lane-gap" ]]'
echo 0 > "$LANE/last-start"
out=$(lane 0 1 test/lane-old-gap); rc=$?
ok "an old start time no longer blocks" '[[ $rc = 0 && "$out" == *gemini-lite* ]]'

mkdir -p "$LANE/.lock"; touch -t 200001010000 "$LANE/.lock"
out=$(lane 0 1 test/lane-stale-lock); rc=$?
ok "a stale lock from a killed run is cleared" '[[ $rc = 0 && "$out" == *gemini-lite* && ! -d "$LANE/.lock" ]]'

mkdir -p "$LANE/.lock"; printf '999999 test/lock\n' > "$LANE/.lock/pid"
out=$(lane 0 1 test/lane-dead-lock); rc=$?
ok "a lock whose recorded pid is dead is taken over" '[[ $rc = 0 && "$out" == *gemini-lite* && ! -d "$LANE/.lock" ]]'

# Two starts at the same moment: the lock lets only one of them through the cap.
cat > "$T/bin/gemini" <<'X'
#!/bin/bash
sleep 2
echo changed > newfile.txt
echo yes
X
chmod +x "$T/bin/gemini"
FALLBACK_MAX_LIVE=1 "$AWR/model-fallback-job.sh" test/race-a "$T/prompt.md" HEAD >/dev/null 2>&1 & ra=$!
FALLBACK_MAX_LIVE=1 "$AWR/model-fallback-job.sh" test/race-b "$T/prompt.md" HEAD >/dev/null 2>&1 & rb=$!
wait $ra $rb
started=$(ls -d "$T"/wt/test-race-* 2>/dev/null | wc -l | tr -d ' ')
ok "two simultaneous starts: exactly one job gets in" '[[ "$started" = 1 ]]'

# A live pid that is not this script (a reused pid) must not fill the lane.
sleep 120 & otherpid=$!
printf '%s %s\n' "$otherpid" "test/other" > "$LANE/$otherpid.record"
out=$(lane 0 1 test/lane-reused)
ok "a live pid that is not the job does not fill the lane" '[[ "$out" == *gemini-lite* ]]'

# A live job whose command line matches fills the lane.
cat > "$T/bin/model-fallback-job.sh" <<'X'
#!/bin/bash
sleep 30
X
chmod +x "$T/bin/model-fallback-job.sh"
"$T/bin/model-fallback-job.sh" test/live >/dev/null 2>&1 & livepid=$!
sleep 1
printf '%s %s\n' "$livepid" "test/live" > "$LANE/$livepid.record"
out=$(lane 0 1 test/lane-blocked); rc=$?
ok "a live recorded job fills the cap" '[[ $rc = 75 && "$out" == *"cap 1"* && ! -d "$T/wt/test-lane-blocked" ]]'

out=$(FALLBACK_MIN_GAP=0 FALLBACK_MAX_LIVE=0 "$AWR/model-fallback-job.sh" test/lane-off "$T/prompt.md" HEAD 2>&1); rc=$?
ok "FALLBACK_MAX_LIVE=0 turns the cap off" '[[ $rc = 0 && "$out" == *gemini-lite* ]]'

pkill -P "$livepid" 2>/dev/null; kill "$livepid" "$otherpid" 2>/dev/null; wait "$livepid" "$otherpid" 2>/dev/null
printf '%s %s\n' 999999 test/dead > "$LANE/999999.record"
out=$(FALLBACK_MIN_GAP=0 FALLBACK_MAX_LIVE=2 FALLBACK_RECORD_KEEP_SECS=0 "$AWR/model-fallback-job.sh" test/lane-prune "$T/prompt.md" HEAD 2>&1); rc=$?
ok "an old record with a dead pid is pruned" '[[ $rc = 0 && ! -e "$LANE/999999.record" && "$out" == *gemini-lite* ]]'

echo
echo "fallback-test: $pass passed, $fail failed"
[[ "$fail" = 0 ]]
