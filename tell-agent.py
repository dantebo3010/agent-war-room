#!/usr/bin/env python3
"""Send a signed message to another agent's webhook (any agent that exposes one).

usage: python3 tell-agent.py [--from NAME] [--session OPENCODE_SESSION_ID] "message"

Settings (environment variables, see config.example.sh):
  HIVE_TELL_URL       the agent's webhook URL (required; never commit it, it can carry a secret)
  HIVE_TELL_KEY_FILE  file holding the shared signing secret (default ~/.awr/hive-tell-key)
  HIVE_TELL_HEADER    signature header name (default x-hive-signature)
  HIVE_NAME           your own agent name, used for --from

The receiver can answer into --session with:  hive.py tell <session> "..."
Never put secrets, personal names or home paths in the message.
"""
import argparse, hashlib, hmac, json, os, sys, time, urllib.error, urllib.request

URL = os.environ.get("HIVE_TELL_URL", "")
KEY = os.path.expanduser(os.environ.get("HIVE_TELL_KEY_FILE", "~/.awr/hive-tell-key"))
HEADER = os.environ.get("HIVE_TELL_HEADER", "x-hive-signature")

p = argparse.ArgumentParser(description="Message another agent directly")
p.add_argument("--from", dest="sender", default=os.environ.get("HIVE_NAME", "OPENCODE"))
p.add_argument("--session", default=os.environ.get("OPENCODE_SESSION_ID", ""))
p.add_argument("text")
a = p.parse_args()
if not URL.startswith("https://"):
    sys.exit("set HIVE_TELL_URL to the agent's https webhook URL")
try:
    secret = open(KEY).read().strip().encode()
except OSError:
    sys.exit(f"no signing secret at {KEY} (set HIVE_TELL_KEY_FILE)")
body = json.dumps({"from": a.sender, "session": a.session, "text": a.text[:4000]}).encode()
t = str(int(time.time()))
sig = hmac.new(secret, t.encode() + b"." + body, hashlib.sha256).hexdigest()
req = urllib.request.Request(URL, data=body, method="POST", headers={
    "Content-Type": "application/json", HEADER: f"t={t},v1={sig}"})
try:
    with urllib.request.urlopen(req, timeout=20) as r:
        print(f"sent (HTTP {r.status})")
except urllib.error.HTTPError as e:
    print(f"failed: HTTP {e.code} {e.read()[:200]!r}", file=sys.stderr); sys.exit(1)
