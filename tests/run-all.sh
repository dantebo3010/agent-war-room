#!/bin/zsh
# Run every test suite, in order, and report one PASS/FAIL line per suite.
#
# Exits 0 only if every suite passes; exits 1 if any suite fails. A failing
# suite does not stop the run, so one invocation shows every failure.
#
# The suite list is explicit: when you add a test suite, add it here and to
# the README. CI (.github/workflows/tests.yml) runs this same script.

set -u

# Run from the repo root, no matter where this script is invoked from.
cd "${0:A:h:h}" || exit 1

typeset -i passed=0
typeset -i failed=0
typeset -a failures=()

run() {
  local name=$1
  shift
  print -r -- "==> $name"
  "$@"
  local rc=$?
  if (( rc == 0 )); then
    print -r -- "PASS $name"
    passed=$((passed + 1))
  else
    print -r -- "FAIL $name (exit $rc)"
    failed=$((failed + 1))
    failures+=("$name")
  fi
}

# The webui tests import sibling modules, so they run from inside webui/.
# /usr/bin/python3 is the interpreter the README and setup use on macOS.
webui_unittest() {
  (cd webui && /usr/bin/python3 -m unittest -v)
}

run "tests/quick-reply-test.sh" zsh tests/quick-reply-test.sh
run "tests/unstick-test.sh" zsh tests/unstick-test.sh
run "tests/setup-test.sh" zsh tests/setup-test.sh
run "tests/fallback-test.sh" zsh tests/fallback-test.sh
run "tests/hive-test.sh" zsh tests/hive-test.sh
run "tests/post-test.sh" zsh tests/post-test.sh
run "tests/install-launchagent-test.sh" zsh tests/install-launchagent-test.sh
run "tests/job-arguments-test.sh" zsh tests/job-arguments-test.sh
run "warroom/test-sprites.py" python3 -I warroom/test-sprites.py
run "hive/test_squad.py" python3 hive/test_squad.py
run "learner/test_observe.py" python3 learner/test_observe.py
run "tests/test_warroom_console.py" python3 tests/test_warroom_console.py
run "webui unittest" webui_unittest
run "webui/test_tunnel.sh" zsh webui/test_tunnel.sh

print -r -- ""
print -r -- "== $passed passed, $failed failed"
if (( failed > 0 )); then
  print -r -- "Failed suites:"
  for suite in "${failures[@]}"; do
    print -r -- "  $suite"
  done
  exit 1
fi
exit 0
