#!/bin/bash
# Tests for the fallback runner with stub binaries. No real API calls. Run: tests/fallback-test.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; AWR="$(dirname "$HERE")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export AWR_KEYS_DIR="$T/keys" AWR_HOME="$T/home" AWR_REPO="$T/repo" FALLBACK_WT_ROOT="$T/wt"
export AWR_CONFIG_FILE="$T/config.sh"
mkdir -p "$AWR_KEYS_DIR" "$AWR_HOME" "$T/bin"; chmod 700 "$AWR_KEYS_DIR"
export PATH="$T/bin:$PATH" GEMINI_CMD=gemini OPENCODE_CMD=opencode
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

echo
echo "fallback-test: $pass passed, $fail failed"
[[ "$fail" = 0 ]]
