#!/bin/zsh
# Exercise the installer with a disposable home and no real launchctl.
set -eu
script=${0:A:h:h}/install-launchagent.sh
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp" AWR_HOME="$tmp/state" AWR_KEYS_DIR="$tmp/keys"
export AWR_CONFIG_FILE="$tmp/config.sh" WARROOM_LOG="$tmp/war.log"
mkdir "$tmp/bin"
printf '#!/bin/sh\necho "$1" >> "$HOME/calls"\n' > "$tmp/bin/launchctl"
chmod +x "$tmp/bin/launchctl"
export PATH="$tmp/bin:$PATH"

for flag in -h --help; do
  usage=$(zsh "$script" "$flag")
  [[ "$usage" == *install*print*remove* ]]
done
for arg in rmove --unknown; do
  if zsh "$script" "$arg" > "$tmp/out" 2>&1; then
    echo "unexpected success for $arg" >&2
    exit 1
  fi
  grep -q 'install.*print.*remove' "$tmp/out"
done
[[ ! -e "$tmp/state" && ! -e "$tmp/Library" && ! -e "$tmp/calls" ]]
zsh "$script" print > "$tmp/preview"
grep -q '<plist' "$tmp/preview"
[[ ! -e "$tmp/Library" && ! -e "$tmp/calls" ]]
echo "help, typos and print left the LaunchAgents directory untouched"

plist="$tmp/Library/LaunchAgents/com.example.warroom-watchdog.plist"
for mode in default explicit; do
  : > "$tmp/calls"
  if [[ "$mode" == default ]]; then
    zsh "$script" > /dev/null
  else
    zsh "$script" install > /dev/null
  fi
  cmp "$tmp/preview" "$plist"
  [[ "$(cat "$tmp/calls")" == $'bootout\nbootstrap' ]]
  zsh "$script" remove > /dev/null
  [[ ! -e "$plist" && "$(tail -1 "$tmp/calls")" == bootout ]]
done
echo "both install forms and remove passed with a stub launchctl"
