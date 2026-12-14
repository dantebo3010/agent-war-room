#!/bin/bash
# Tests for team switching. Temp HOME/keys/config; never touches the real ~/.awr. Run: tests/setup-test.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; AWR="$(dirname "$HERE")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export AWR_KEYS_DIR="$T/keys" AWR_CONFIG_FILE="$T/config.sh"
export SETUP_SMOKE_CMD='echo answered in 1 second: yes'
mkdir -p "$AWR_KEYS_DIR"; chmod 700 "$AWR_KEYS_DIR"
for k in gemini-key nvidia-key openrouter-key opencode-key cloudflare-key cloudflare-account-id; do
  printf 'secret-%s\n' "$k" > "$AWR_KEYS_DIR/$k"; chmod 600 "$AWR_KEYS_DIR/$k"
done
pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass + 1)); echo "ok   $1"; else fail=$((fail + 1)); echo "FAIL $1"; fi; }
snapshot() { (cd "$AWR_KEYS_DIR" && for f in *-key *-account-id; do [ -f "$f" ] && printf '%s %s\n' "$f" "$(cksum < "$f")"; done) | sort; }
run() { "$AWR/setup.sh" "$@"; }

before="$(snapshot)"

run --list >/dev/null 2>&1
ok "--list works" '[[ $? = 0 ]]'
out="$(run --list)"
ok "--list names all four teams" '[[ "$out" == *zero-dollar* && "$out" == *budget* && "$out" == *heavyweight* && "$out" == *student-teacher* ]]'

run --dry-run --preset budget >/dev/null 2>&1
ok "--dry-run writes nothing" '[[ ! -e "$AWR_KEYS_DIR/active-preset" ]]'

run --preset budget >/dev/null 2>&1
ok "apply budget sets the active team" '[[ "$(cat "$AWR_KEYS_DIR/active-preset")" = budget ]]'
run --preset heavyweight >/dev/null 2>&1
ok "switching remembers the previous team" '[[ "$(cat "$AWR_KEYS_DIR/previous-preset")" = budget ]]'
run --preset student-teacher >/dev/null 2>&1
run --preset zero-dollar >/dev/null 2>&1
ok "zero-dollar applies with a free key" '[[ "$(cat "$AWR_KEYS_DIR/active-preset")" = zero-dollar ]]'
ok "switching never changes or deletes a key file" '[[ "$before" = "$(snapshot)" ]]'

run --undo >/dev/null 2>&1
ok "--undo goes back one team" '[[ "$(cat "$AWR_KEYS_DIR/active-preset")" = student-teacher ]]'

printf 'FALLBACK_TIERS="custom-tier"\nPLANNER_MODEL="my-planner"\n' > "$AWR_CONFIG_FILE"
out="$(run --status)"
ok "config.sh FALLBACK_TIERS wins over the preset" '[[ "$out" == *custom-tier* ]]'
ok "config.sh values are shown as overrides" '[[ "$out" == *"PLANNER_MODEL=my-planner"* ]]'

allout="$(run --status; run --list; run --presets-json; run --setup-json)"
ok "no key value appears in any status or JSON output" '[[ "$allout" != *secret-* ]]'

printf 'fresh-value\n' | run --set-key nvidia-key >/dev/null 2>&1
ok "--set-key writes mode 600" '[[ "$(stat -c %a "$AWR_KEYS_DIR/nvidia-key" 2>/dev/null || stat -f %Lp "$AWR_KEYS_DIR/nvidia-key")" = 600 ]]'
ok "--set-key stores the value" '[[ "$(cat "$AWR_KEYS_DIR/nvidia-key")" = fresh-value ]]'
printf 'x\n' | run --set-key ../evil >/dev/null 2>&1
ok "--set-key rejects unknown names" '[[ $? != 0 ]]'

run --presets-json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert len(d["presets"]) == 4' 2>/dev/null
ok "--presets-json is valid JSON with four teams" '[[ $? = 0 ]]'
run --setup-json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["keys"]["gemini-key"] == "set"' 2>/dev/null
ok "--setup-json reports key status set/missing only" '[[ $? = 0 ]]'

T2="$(mktemp -d)"
AWR_KEYS_DIR="$T2/keys" run --preset zero-dollar >/dev/null 2>&1
ok "zero-dollar refuses to apply with no free key" '[[ $? = 2 ]]'
AWR_KEYS_DIR="$T2/keys" run --dry-run --preset zero-dollar >/dev/null 2>&1
ok "zero-dollar dry-run still previews with no keys" '[[ $? = 0 ]]'
rm -rf "$T2"

echo
echo "setup-test: $pass passed, $fail failed"
[[ "$fail" = 0 ]]
