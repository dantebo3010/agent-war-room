#!/bin/bash
# Exercise argument handling without starting a builder or planner.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -r "$tmp"' EXIT
export HOME="$tmp" AWR_HOME="$tmp/room" AWR_REPO="$tmp/missing"
export AWR_CONFIG_FILE="$tmp/no-config"

expect_error() {
  local expected=$1
  shift
  if "$@" >"$tmp/stdout" 2>"$tmp/stderr"; then
    echo "expected rejection: $*" >&2
    exit 1
  fi
  test ! -s "$tmp/stdout"
  grep -Fqx "$expected" "$tmp/stderr"
}

help=$(./claude-job.sh -h)
test "$help" = "$(sed -n '2,5p' claude-job.sh)"
expect_error 'usage: claude-job.sh show <thread-id>' ./claude-job.sh show
expect_error 'show requires T3 Code' ./claude-job.sh show abc
expect_error "$(sed -n '4p' claude-job.sh)" ./claude-job.sh feat/x
expect_error "AWR_REPO is not a folder: $AWR_REPO" ./claude-job.sh feat/x prompts/lead-job.example.md
expect_error "AWR_REPO is not a folder: $AWR_REPO" zsh opus-plan.sh prompts/lead-job.example.md
echo "Job argument checks passed."
