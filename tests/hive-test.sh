#!/bin/bash
# Smoke test for hive / brain / council / tell-agent with a throwaway HIVE_HOME. No model, no network.
# Run: tests/hive-test.sh   (the squad round has its own test: python3 hive/test_squad.py)
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; AWR="$(dirname "$HERE")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export HIVE_HOME="$T/home" AWR_HOME="$T/home" HIVE_NAME=TESTER WARROOM_LOG="$T/home/warroom/WARROOM.log" OPENCODE_DB="$T/none.db"
mkdir -p "$HIVE_HOME/warroom"
pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass + 1)); echo "ok   $1"; else fail=$((fail + 1)); echo "FAIL $1"; fi; }
hive() { python3 "$AWR/hive/hive.py" "$@"; }

hive remember --to decisions --text "Ship the small version first." --source "test" >/dev/null 2>&1
ok "remember creates the memory file" '[[ -s "$HIVE_HOME/memory/decisions.md" ]]'
python3 "$AWR/brain/brain.py" index >/dev/null 2>&1
ok "search finds the remembered entry" '[[ "$(hive search "small version")" == *decisions* ]]'
ok "the index lives under HIVE_HOME, not the repo" '[[ -f "$HIVE_HOME/.brain/brain.db" && ! -e "$AWR/brain/brain.db" ]]'

thread="$(python3 "$AWR/council/council.py" open --topic "Which test next?" --agents "a,b" | tail -1)"
ok "council opens a thread under HIVE_HOME" '[[ "$thread" == "$HIVE_HOME"/council/threads/* ]]'
hive say "I vote for the small one" --thread "$(basename "$thread")" --kind position >/dev/null 2>&1
ok "hive say posts as HIVE_NAME" 'grep -q "from: TESTER" "$thread"/entries/0001-*.md'
ok "hive status lists the open thread" '[[ "$(hive status)" == *"open threads (1)"* ]]'
ok "hive say refuses to run without an identity" '! HIVE_NAME= hive say "x" --thread "$(basename "$thread")" >/dev/null 2>&1'
br="$(hive brief --no-prs 2>&1)"
ok "hive brief runs offline" '[[ "$br" == *"disk:"* ]]'
ok "hive session fails clearly with no OpenCode database" '[[ "$(hive session --list 2>&1)" == *"no OpenCode database"* ]]'
ok "hive meet --dry-run prints the call" '[[ "$(hive meet --topic "which db?" --dry-run)" == DRY\ RUN* ]]'
sq="$(hive squad "test" --dry-run 2>&1)"
ok "shipped squad rosters pass a dry run" '[[ "$sq" == *"nothing is called"* ]]'

# meet.py must never run Claude uncapped: stub `claude` records its arguments; the first call fails so the fallback call runs too.
mkdir -p "$T/bin"; : > "$T/claude-args"
cat > "$T/bin/claude" <<X
#!/bin/bash
echo "\$*" >> "$T/claude-args"
exit 1
X
chmod +x "$T/bin/claude"
PATH="$T/bin:$PATH" python3 "$AWR/hive/meet.py" plan --topic "which db should we use?" >/dev/null 2>&1
ok "meet.py runs and makes both Claude calls" '[[ "$(wc -l < "$T/claude-args" | tr -d " ")" = 2 ]]'
ok "every Claude call in meet.py has --max-turns" '! grep -vq -e "--max-turns [1-5]" "$T/claude-args"'

out="$(HIVE_TELL_URL="" python3 "$AWR/tell-agent.py" "hi" 2>&1)"
ok "tell-agent refuses without a webhook URL" '[[ "$out" == *HIVE_TELL_URL* ]]'

echo
echo "hive-test: $pass passed, $fail failed"
[[ "$fail" = 0 ]]
