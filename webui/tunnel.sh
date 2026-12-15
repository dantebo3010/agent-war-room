#!/bin/zsh
# Free Cloudflare quick tunnel for the war-room web page.
# Start it in the background if it isn't running. Safe to call every minute (watchdog.sh, wake.sh).
# Writes the current public URL to CURRENT_URL whenever it changes, and keeps the fixed bookmark
# (your own Cloudflare Worker, see README) pointing at it. Quick-tunnel URLs change on every restart.
# Settings (env vars; or put them in ../config.sh): WEBUI_BOOKMARK_URL  = the Worker's /update URL (placeholder by default: no push)
#                                                   WEBUI_BOOKMARK_SECRET_FILE = local file holding the Worker's shared secret
#                                                   TUNNEL_CF = path of the cloudflared binary, TUNNEL_PORT = local port (8787)
# Stop for good: touch webui/TUNNEL_OFF   (and kill our cloudflared quick-tunnel process).
D=${0:A:h}
[[ -f $D/../config.sh ]] && source $D/../config.sh
CF=${TUNNEL_CF:-$(command -v cloudflared || echo ~/.local/bin/cloudflared)}
LOG=$D/tunnel.log
BOOKMARK=${WEBUI_BOOKMARK_URL:-https://warroom-bookmark.YOUR-SUBDOMAIN.workers.dev/update}
SECRET_FILE=${WEBUI_BOOKMARK_SECRET_FILE:-$HOME/.awr/bookmark-secret}   # you create it; never commit it
PORT=${TUNNEL_PORT:-8787}             # overridable so tests never touch the real tunnel
POST=${TUNNEL_POST:-$D/../warroom/post.sh}
BACKOFF=$D/.tunnel-backoff            # epoch of the last 429 from Cloudflare; no new start for 2 minutes
[[ -e $D/TUNNEL_OFF ]] && exit 0
# one copy of this script at a time (watchdog + wake.sh could overlap); stale lock (>3 min) is removed
LOCK=$D/tunnel.lock
if ! mkdir $LOCK 2>/dev/null; then
  (( $(date +%s) - $(stat -f %m $LOCK) > 180 )) && rm -rf $LOCK && mkdir $LOCK 2>/dev/null || exit 0
fi
trap 'rm -rf $LOCK' EXIT

push_bookmark() {
  [[ $BOOKMARK == *YOUR-SUBDOMAIN* ]] && return 0       # placeholder not configured: no bookmark
  [[ -s $D/CURRENT_URL && -s $SECRET_FILE ]] || return 0
  [[ "$(cat $D/bookmark.synced 2>/dev/null)" == "$(cat $D/CURRENT_URL)" ]] && return 0
  local res
  res=$(curl -s -m 20 -X POST -H "Authorization: Bearer $(cat $SECRET_FILE)" --data-binary "@$D/CURRENT_URL" $BOOKMARK)
  if [[ $res == saved ]]; then
    cp $D/CURRENT_URL $D/bookmark.synced
    echo "$(date '+%F %H:%M') bookmark updated" >> $LOG
  else
    echo "$(date '+%F %H:%M') bookmark update failed, will retry" >> $LOG
  fi
}

# Find our quick tunnel by its full command line (ps truncates long lines on macOS, so use pgrep -f). Never matches T3's own cloudflared.
live=$(pgrep -f "cloudflared tunnel --no-autoupdate --url http://127\.0\.0\.1:$PORT\$" | sort -n)
typeset -a lv; lv=(${(f)live})
pid=${lv[1]}
# if more than one of ours is running, keep the oldest and stop the extras
killed=0
for extra in ${lv[2,-1]}; do [[ -n $extra ]] && kill $extra 2>/dev/null && killed=1 && echo "$(date '+%F %H:%M') stopped duplicate quick tunnel $extra" >> $LOG; done
if (( killed )) && [[ -f $D/tunnel-$pid.log ]]; then
  u=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' $D/tunnel-$pid.log | tail -1)
  [[ -n $u ]] && print -r -- "$u" > $D/CURRENT_URL
fi
# Is the running quick tunnel still serving? Cloudflare expires quick tunnels but leaves the process alive.
tunnel_dead() {  # $1 = pid; succeeds (true) when the tunnel is dead
  local plog=$D/tunnel-$1.log u code born
  [[ -f $plog ]] && tail -20 $plog | grep -q 'Tunnel not found' && return 0
  born=$(stat -f %B $plog 2>/dev/null || echo 0)
  (( $(date +%s) - born < 90 )) && return 1        # just started: URL may not resolve yet
  u=$(cat $D/CURRENT_URL 2>/dev/null); [[ -n $u ]] || return 1
  code=$(curl -s -o /dev/null --max-time 10 -w '%{http_code}' "$u" 2>/dev/null)
  [[ -z $code || $code == 000 || $code == 5?? ]]
}
if [[ -n $pid ]]; then
  if tunnel_dead $pid; then
    echo "$(date '+%F %H:%M') tunnel $pid is dead (expired or unreachable); stopping it and starting a new one" >> $LOG
    kill $pid 2>/dev/null; sleep 1; kill -9 $pid 2>/dev/null   # only the quick tunnel pid from pgrep above
    pid=""; rm -f $D/tunnel.pid
  else
    echo $pid > $D/tunnel.pid
    push_bookmark
    exit 0
  fi
fi
# Cloudflare said 429 (too many quick tunnels) recently: wait 2 minutes, no tight loop
[[ -s $BACKOFF ]] && (( $(date +%s) - $(cat $BACKOFF) < 120 )) && exit 0
old=$(cat $D/CURRENT_URL 2>/dev/null)
[[ -f $LOG ]] && (( $(stat -f %z $LOG) > 1000000 )) && mv -f $LOG $LOG.old
mark=$( [[ -f $LOG ]] && wc -c < $LOG || echo 0 )
rm -f $D/tunnel-[0-9]##.log(N)
PLOG=$D/tunnel-new.log; rm -f $PLOG
nohup $CF tunnel --no-autoupdate --url http://127.0.0.1:$PORT >> $PLOG 2>&1 &
echo $! > $D/tunnel.pid
mv -f $PLOG $D/tunnel-$!.log
disown 2>/dev/null
# wait up to 40 s for the NEW url (only look at log written after this start)
url=""
for i in {1..40}; do
  url=$(cat $D/tunnel-$(cat $D/tunnel.pid).log 2>/dev/null | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1)
  [[ -n $url ]] && break
  kill -0 $(cat $D/tunnel.pid) 2>/dev/null || break   # exited early (e.g. 429)
  sleep 1
done
if [[ -z $url ]] && grep -q 'status 429' $D/tunnel-$(cat $D/tunnel.pid).log 2>/dev/null; then
  date +%s > $BACKOFF
  echo "$(date '+%F %H:%M') Cloudflare 429 on new tunnel; backing off 2 minutes" >> $LOG
fi
[[ -n $url ]] && rm -f $BACKOFF
if [[ -n $url ]] && [[ "$(cat $D/CURRENT_URL 2>/dev/null)" != "$url" ]]; then
  print -r -- "$url" > $D/CURRENT_URL
  echo "$(date '+%F %H:%M') new tunnel URL saved to CURRENT_URL" >> $LOG
  [[ -n $old ]] && $POST "${WATCHDOG_NAME:-Watchdog}" "The phone page link had died, so I made a new one. Your bookmark still works."
fi
push_bookmark
exit 0
