#!/usr/bin/python3
"""Private war-room web page server (stdlib only). Binds 127.0.0.1 only. See README.md.
Never logs bodies, cookies or passwords."""
import datetime, fcntl, hashlib, hmac, json, os, re, secrets, signal, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
BUS = os.environ.get("BUS_DIR", os.path.dirname(HERE))  # the agent-war-room folder (AWR_HOME)
STATE = os.environ.get("WEBUI_STATE_DIR", HERE)  # tests only
WARROOM = os.environ.get("WARROOM_LOG", os.path.join(BUS, "warroom", "WARROOM.log"))
POST_SH = os.environ.get("POST_SH", os.path.join(BUS, "warroom", "post.sh"))
WAKE_SH = os.environ.get("WAKE_SH", os.path.join(BUS, "wake.sh"))
FREE_ASK_SH = os.environ.get("FREE_ASK_SH", os.path.join(BUS, "free-ask.sh"))
SETUP_SH = os.environ.get("SETUP_SH", os.path.join(BUS, "setup.sh"))
PRESET_IDS = ("zero-dollar", "budget", "heavyweight", "student-teacher")
KEY_NAMES = {"gemini-key", "openrouter-key", "nvidia-key", "opencode-key", "cloudflare-key", "cloudflare-account-id"}
PLAN = os.environ.get("PLAN_FILE", os.path.join(BUS, "TODAY-PLAN.md"))
PW_FILE = os.environ.get("WEBUI_PASSWORD_FILE", os.path.join(HOME, ".awr", "webui-password"))
DEFAULT_PORT = 8787
HOST = "127.0.0.1"  # never anything else
LOGF = os.path.join(STATE, "server.log")
SECRET_FILE = os.path.join(STATE, ".secret")
COOKIE = "warroom_session"
SESSION_SECS = 30 * 86400
MAX_BODY = 20000
MAX_POST = 2000
VOICE_TIMEOUT = 120  # free-ask.sh tries its free models in turn, then a local last resort
VOICE_MAX_REPLY = 800
ST = os.path.join(BUS, ".watchdog-state")
NUDGE_TEXT = "Keep going please, and tell me where things stand. (sent from my phone)"
STATIC = {"/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/icon-180.png": ("icon-180.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png")}
FAIL_LIMIT, FAIL_WINDOW = 5, 60

_log_lock = threading.Lock()
_fail_lock = threading.Lock()
_fails = []


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n"
    with _log_lock:
        try:
            if os.path.exists(LOGF) and os.path.getsize(LOGF) > 1_000_000:
                with open(LOGF, "rb") as f:
                    f.seek(-200_000, 2)
                    tail = f.read()
                tail = tail[tail.find(b"\n") + 1:]
                with open(LOGF, "wb") as f:
                    f.write(tail)
            with open(LOGF, "a") as f:
                f.write(line)
        except Exception:
            pass


# ---------- password + sessions ----------
def read_password():
    try:
        with open(PW_FILE, errors="replace") as f:
            return f.read().strip()
    except Exception:
        return ""


def get_secret():
    try:
        with open(SECRET_FILE, "rb") as f:
            s = f.read()
        if len(s) >= 32:
            return s
    except OSError:
        pass
    s = secrets.token_hex(32).encode()
    fd = os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(s)
    os.chmod(SECRET_FILE, 0o600)
    return s


def _key(pw):
    # Changing the password invalidates old sessions.
    return get_secret() + b"|" + hashlib.sha256(pw.encode()).digest()


def make_session(pw):
    body = "%d.%s" % (int(time.time()) + SESSION_SECS, secrets.token_hex(8))
    sig = hmac.new(_key(pw), body.encode(), hashlib.sha256).hexdigest()
    return body + "." + sig


def check_session(token, pw):
    try:
        exp, nonce, sig = token.split(".")
        want = hmac.new(_key(pw), ("%s.%s" % (exp, nonce)).encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, want) and int(exp) > time.time()
    except Exception:
        return False


def rate_limited():
    now = time.time()
    with _fail_lock:
        _fails[:] = [t for t in _fails if now - t < FAIL_WINDOW]
        return len(_fails) >= FAIL_LIMIT


def note_fail():
    with _fail_lock:
        _fails.append(time.time())


# ---------- war room helpers (same logic as telegram/bridge.py) ----------
def run_out(argv, limit=3500, timeout=120):
    try:
        r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
                           stdin=subprocess.DEVNULL, universal_newlines=True, errors="replace")
        out = r.stdout.strip()
    except Exception as e:
        out = "failed: " + type(e).__name__
    return (out[:limit] or "(no output)")


def tail_lines(path, n):
    """Last n lines of a file (read from the end, tolerant of bad UTF-8)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            pos, buf = size, b""
            while pos > 0 and buf.count(b"\n") <= n:
                step = min(65536, pos)
                pos -= step
                f.seek(pos)
                buf = f.read(step) + buf
        lines = buf.decode("utf-8", "replace").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        return [l.rstrip("\r")[:4000] for l in lines[-n:]]
    except Exception:
        return []


def run_cmd(cmd):
    if cmd == "status":
        return run_out(["/bin/zsh", WAKE_SH])
    if cmd == "last":
        return ("\n".join(tail_lines(WARROOM, 15)) or "(empty)")[-3500:]
    if cmd == "plan":
        try:
            with open(PLAN, errors="replace") as f:
                return f.read(3500).strip() or "(empty)"
        except Exception:
            return "No plan file."
    return None


def clean_text(text):
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_POST].strip()


# ---------- war room parsing (pure functions, unit tested) ----------
LINE_RE = re.compile(r"^\[(\d\d:\d\d)\]\s+([^:\]]{1,40}?):\s*(.*)$")
ASK_WORDS = ("your call", "your ok", "needs your", "need your", "approve", "approval", "permission",
             "do you want", "should i", "which one", "confirm")
BLOCK_RE = re.compile(r"\b(blocked|blocker|stuck|crashed|failed|stopped a test run|out of usage|gave up|is red|went red|ci red|main is red|tests? (are )?failing)\b", re.I)
NOT_BLOCK_RE = re.compile(r"honest limit|could not check", re.I)
SKIP_NAMES = ("BOSS", "LEAD-HELPER")
DONE_RE = re.compile(r"\b(done|finished|completed|fixed|landed|shipped)\b|now public", re.I)
MERGED_RE = re.compile(r"\bmerged\b", re.I)
NEG_BEFORE_RE = re.compile(r"\b(not|never|isn't|wasn't|aren't|hasn't|haven't|until|before|once|to be|will be|yet to be|not yet)\b|n't", re.I)
STRONG_DONE_RE = re.compile(r"\bmerged as pr\b|\bis now merged\b", re.I)
BAD_RE = re.compile(r"\b(fail|failed|mismatch|differ|wrong)\b", re.I)
GOOD_RE = re.compile(r"\b(pass|passed|match|matches|identical|ok)\b", re.I)
MENTION_RE = re.compile(r"\b(boss|owner)\b", re.I)


def parse_line(line):
    """'[HH:MM] NAME: text' -> (time, name, text) or None."""
    m = LINE_RE.match(line)
    return (m.group(1), m.group(2).strip(), " ".join(m.group(3).split())) if m else None


def cut(text, n):
    return text if len(text) <= n else text[:n - 3] + "..."


def is_question(name, text):
    if name.upper() in ("BOSS", "TEST", "WATCHDOG") or not MENTION_RE.search(text):
        return False
    low = text.lower()
    return text.endswith("?") or any(w in low for w in ASK_WORDS)


def find_needs(lines, first_no=1):
    """Questions for the boss in these war-room lines. Line i gets id first_no + i."""
    parsed = [parse_line(l) for l in lines]
    items, hidden = [], 0
    for i, p in enumerate(parsed):
        if not p or not is_question(p[1], p[2]):
            continue
        later = [q[2] for q in parsed[i + 1:] if q and q[1].upper() == "BOSS"]
        if any('Re "' + p[2][:40] in t for t in later):
            continue
        if later:
            hidden += 1
            continue
        items.append({"id": str(first_no + i), "time": p[0], "name": p[1], "text": cut(p[2], 1000), "quote": p[2][:70]})
    note = ("I find questions by their wording, so I may miss one phrased differently. Check the Chat tab too.")
    if hidden:
        note += " %d older question%s hidden because you wrote something after %s (probably answered)." % (
            hidden, "" if hidden == 1 else "s", "it" if hidden == 1 else "them")
    return {"items": items[::-1][:5], "hidden_older": hidden, "note": note}


def is_blocker(text):
    """Strong signals only. A bare 'failed' does not count in an honest-limits line."""
    m = BLOCK_RE.search(text)
    if not m:
        return False
    if m.group(1).lower() == "failed" and NOT_BLOCK_RE.search(text):
        return any(x.group(1).lower() != "failed" for x in BLOCK_RE.finditer(text))
    return True


def positive_match(rx, text, within=None):
    """True if rx matches somewhere NOT negated ('not merged', 'never done', 'until merged', ...).
    within: only count matches that start before this index."""
    for m in rx.finditer(text):
        if within is not None and m.start() >= within:
            continue
        a = max(text.rfind(c, 0, m.start()) for c in ".!?;") + 1
        if NEG_BEFORE_RE.search(text[max(a, m.start() - 20):m.start()]):
            continue
        ends = [i for i in (text.find(c, m.end()) for c in ".!?;") if i >= 0]
        sentence = text[a:min(ends) if ends else len(text)]
        word = re.escape(m.group(0).split()[-1])
        if re.search(r"\bnot\s+" + word + r"\b", sentence, re.I):
            continue
        return True
    return False


def classify_progress(lines, n=40):
    """Progress items (merge/done/blocker/test), newest first, at most n, at most 12 of kind test."""
    out, tests = [], 0
    for line in reversed(lines):
        p = parse_line(line)
        if not p or p[1].upper() in SKIP_NAMES or p[2].endswith("?"):
            continue
        time_, name, text = p
        if name.upper() == "TEST":
            kind = "test"
            ok = False if BAD_RE.search(text) else (True if GOOD_RE.search(text) else None)
            if tests >= 12:
                continue
            tests += 1
        elif positive_match(MERGED_RE, text):
            kind, ok = "merge", None
        elif STRONG_DONE_RE.search(text) or positive_match(re.compile(r"\bdone\b", re.I), text, within=40):
            kind, ok = "done", None  # "done:" up front beats cleanup words like "stuck processes stopped"
        elif is_blocker(text):
            kind, ok = "blocker", None
        elif positive_match(DONE_RE, text):
            kind, ok = "done", None
        else:
            continue
        out.append({"time": time_, "name": name, "kind": kind, "ok": ok, "text": cut(text, 240)})
        if len(out) >= n:
            break
    return out


def parse_plan(text):
    banner, items, title = "", [], False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(("You are Antigravity", "Loop until")):
            break
        if not line:
            continue
        if line.startswith("***"):
            if not banner:
                banner = line.strip("* ").strip()
            continue
        if line.startswith("# ") and not title:
            title = True
            continue  # the title line
        if not re.search(r"\w", line):
            continue
        done = "DONE" in line
        line = re.sub(r"^Owner ask (?:PARTLY )?DONE\b[^()]*(?:\([^)]*\))?:\s*", "", line)
        items.append({"done": done, "text": cut(line, 300)})
        if len(items) >= 40:
            break
    return banner, items


# ---------- are they working (pure parts + cache) ----------
def now_dt():
    t = os.environ.get("TEST_NOW")  # tests only: "HH:MM"
    if t:
        try:
            h, m = t.split(":")
            return datetime.datetime.now().replace(hour=int(h), minute=int(m), second=0, microsecond=0)
        except ValueError:
            pass
    return datetime.datetime.now()


def hm(epoch):
    return time.strftime("%H:%M", time.localtime(epoch))


def parse_jobs(out):
    """claude_status output -> list of job dicts. Side jobs (branch webui/...) are ignored."""
    jobs = []
    for line in out.splitlines():
        f = line.split()
        if len(f) < 4 or f[-2] not in ("working", "frozen") or not f[-1].isdigit():
            continue
        if f[1].startswith("webui/"):
            continue
        jobs.append({"id": f[0], "branch": f[1], "state": f[-2], "idle": int(f[-1])})
    return jobs


def pause_reasons(p, mx):
    """Plain-English reasons new lead jobs do not start, in order of importance."""
    r = []
    if p.get("lead_off"):
        r.append("You paused new jobs. Tap Resume to let them start.")
    if p.get("night"):
        r.append("It is the night pause (22:55 to 07:00), jobs start again in the morning.")
    if p.get("usage_limit_until"):
        r.append("Claude hit its usage limit, new jobs wait until %s." % p["usage_limit_until"])
    if p.get("cap_reached"):
        r.append("The daily limit of %d lead jobs is reached." % mx)
    if p.get("disk_low"):
        r.append("The Mac is low on disk space, so no new job is started.")
    return r


def build_status(jobs, pause, used, mx, disk, starts, claude_line, last_merge, last_running_age, now):
    """jobs: list from parse_jobs, or None = could not check. starts: {job id: start epoch}."""
    lst = []
    for j in jobs or []:
        t = starts.get(j["id"])
        lst.append({"who": "Claude (lead job)", "branch": j["branch"], "since": hm(t) if t else None,
                    "since_mins": int((now - t) // 60) if t else None, "idle_mins": j["idle"] // 60,
                    "state": j["state"], "last_line": claude_line})
    st = {"verdict": "unknown", "headline": "Could not check.", "reason": "", "jobs": lst, "last_merge": last_merge,
          "lead_today": {"used": used, "max": mx}, "disk_free_gb": disk, "pause": pause,
          "checked": {"jobs": jobs is not None, "disk": disk is not None}}
    working = [j for j in lst if j["state"] == "working"]
    frozen = [j for j in lst if j["state"] == "frozen"]
    if jobs is None:
        st["reason"] = "I could not read the list of running jobs just now. It will try again in a few seconds."
    elif working:
        st.update(verdict="yes", headline="Yes, they are working.",
                  reason="%s changed files %d min ago." % (working[0]["branch"], working[0]["idle_mins"]))
    elif frozen:
        st.update(verdict="no", headline="No, they are not working.",
                  reason="%s has not changed any file for %d minutes, it looks stuck." % (frozen[0]["branch"], frozen[0]["idle_mins"]))
    else:
        why = pause_reasons(pause, mx)
        if why:
            st.update(verdict="no", headline="No, they are not working.", reason=why[0])
        elif last_running_age is not None and last_running_age < 15 * 60:
            st.update(verdict="yes", headline="Yes, they are working.",
                      reason="Between jobs, the next one starts by itself.")
        else:
            st.update(verdict="no", headline="No, they are not working.",
                      reason="No job is running right now; the watchdog starts the next one within a few minutes.")
    return st


_jobs_lock = threading.Lock()
_jobs = {"ts": 0.0, "jobs": None, "last_running": None}
JOBS_STALE = 120


def activity_sh():
    return os.environ.get("ACTIVITY_SH", os.path.join(BUS, "agent-activity.sh"))


def refresh_jobs():
    """Ask claude_status once and cache it. Never raises."""
    jobs = None
    try:
        r = subprocess.run(["/bin/zsh", "-c", 'source "$1"; claude_status', "_", activity_sh()],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                           timeout=40, universal_newlines=True, errors="replace")
        jobs = parse_jobs(r.stdout)
        if r.returncode != 0 and not jobs:
            jobs = None
    except Exception:
        jobs = None
    with _jobs_lock:
        _jobs["ts"] = time.time()
        _jobs["jobs"] = jobs
        if jobs:
            _jobs["last_running"] = time.time()


def refresher():
    while True:
        try:
            refresh_jobs()
        except Exception:
            pass
        time.sleep(20)


def lead_starts():
    """lead-starts.log -> list of (date 'YYYY-MM-DD', epoch, id)."""
    out = []
    try:
        with open(os.path.join(ST, "lead-starts.log"), errors="replace") as f:
            for line in f:
                p = line.split()
                if len(p) >= 4 and p[2].isdigit():
                    out.append((p[0], int(p[2]), p[3]))
    except OSError:
        pass
    return out


def count_lines(path):
    n = 0
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                n += chunk.count(b"\n")
    except OSError:
        pass
    return n


def disk_free_gb():
    try:
        v = os.statvfs(HOME)
        return round(v.f_bavail * v.f_frsize / 1024 ** 3, 1)
    except OSError:
        return None


def current_pause(now, used, mx, disk):
    until = None
    try:
        with open(os.path.join(ST, "lead-pause-until")) as f:
            e = int(f.read().strip())
        if e > time.time():
            until = hm(e)
    except (OSError, ValueError):
        pass
    mins = now.hour * 60 + now.minute
    return {"night": mins >= 22 * 60 + 55 or mins < 7 * 60, "lead_off": os.path.exists(os.path.join(BUS, "LEAD_OFF")),
            "usage_limit_until": until, "agy_off": os.path.exists(os.path.join(BUS, "AGY_OFF")),
            "disk_low": disk is not None and disk < 8, "cap_reached": used >= mx}


def lead_max():
    try:
        return int(os.environ.get("LEAD_MAX_DAY") or 100)
    except ValueError:
        return 12


def owner_requests():
    """Active durable owner requests, without exposing raw message history."""
    qdir = os.path.join(ST, "owner-queue")
    try:
        names = os.listdir(qdir)
    except OSError:
        return {"available": False, "error": False, "items": [], "hidden_older": 0}
    items, bad = [], False
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(qdir, name), errors="replace") as f:
                item = json.load(f)
            if not isinstance(item, dict) or item.get("status") not in ("pending", "in_progress"):
                continue
            if not isinstance(item.get("id"), str) or not isinstance(item.get("task"), str):
                raise ValueError("missing request fields")
            attempts = int(item.get("attempts", 0))
            job = item.get("job") if isinstance(item.get("job"), str) else ""
            items.append({"id": item["id"], "task": cut(" ".join(item["task"].split()), 500),
                          "status": item["status"], "job": cut(job, 160), "attempts": max(0, attempts)})
        except (OSError, ValueError, TypeError):
            bad = True
    items.sort(key=lambda x: x["id"], reverse=True)
    return {"available": True, "error": bad, "items": items[:5], "hidden_older": max(0, len(items) - 5)}


def build_overview():
    now = now_dt()
    starts = lead_starts()
    today = now.strftime("%Y-%m-%d")
    used, mx, disk = sum(1 for s in starts if s[0] == today), lead_max(), disk_free_gb()
    lines = tail_lines(WARROOM, 400)
    parsed = [(l, parse_line(l)) for l in lines]
    claude_line = last_merge = None
    for _, p in reversed(parsed):
        if p and not claude_line and p[1].upper() == "CLAUDE":
            claude_line = {"time": p[0], "name": p[1], "text": cut(p[2], 240)}
        if p and not last_merge and p[1].upper() not in ("BOSS", "TEST") and re.search(r"\bmerged\b", p[2], re.I) \
                and not is_question(p[1], p[2]) and not p[2].endswith("?"):
            last_merge = {"time": p[0], "name": p[1], "text": cut(p[2], 240)}
    with _jobs_lock:
        jobs, ts, lr = _jobs["jobs"], _jobs["ts"], _jobs["last_running"]
    if time.time() - ts > JOBS_STALE:
        jobs = None
    age = time.time() - lr if lr else None
    status = build_status(jobs, current_pause(now, used, mx, disk), used, mx, disk, {s[2]: s[1] for s in starts},
                          claude_line, last_merge, age, time.time())
    tail300 = lines[-300:]
    needs = find_needs(tail300, count_lines(WARROOM) - len(tail300) + 1)
    return {"as_of": now.strftime("%H:%M:%S"), "status": status, "needs": needs, "requests": owner_requests()}


# ---------- control ----------
_nudge_lock = threading.Lock()
_last_nudge = 0.0


def post_boss(text):
    try:
        r = subprocess.run([POST_SH, "BOSS", text], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        return r.returncode == 0
    except Exception as e:
        log("post failed: " + type(e).__name__)
        return False


def setup_json(args, stdin_text=None, timeout=20):
    """Run setup.sh (the one shared code path) and return its JSON, or None.
    A key value, when given, goes on stdin only and is never logged or echoed."""
    try:
        r = subprocess.run([SETUP_SH] + args, input=stdin_text, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           text=True, timeout=timeout, env=os.environ.copy())
    except Exception as e:
        log("setup.sh failed: " + type(e).__name__)
        return None
    out = (r.stdout or "").strip()
    if not out:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def do_control(action):
    """-> (ok, plain English message)"""
    global _last_nudge
    lead_off = os.path.join(BUS, "LEAD_OFF")
    if action == "pause":
        try:
            fd = os.open(lead_off, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            return True, "Already paused."
        except OSError:
            return False, "Could not pause."
        with os.fdopen(fd, "w") as f:
            f.write("paused from phone at %s\n" % now_dt().strftime("%H:%M"))
        return True, "Paused. No new lead jobs until you resume. A job that is already running carries on."
    if action == "resume":
        try:
            os.remove(lead_off)
        except FileNotFoundError:
            return True, "Was not paused."
        except OSError:
            return False, "Could not resume."
        return True, "Resumed. The next lead job starts by itself within a few minutes."
    if action != "nudge":
        return False, "Unknown action."
    with _nudge_lock:
        if time.time() - _last_nudge < 60:
            return False, "You nudged a moment ago. Give it a minute."
        if not post_boss(NUDGE_TEXT):
            return False, "Could not post to the war room."
        _last_nudge = time.time()
        lead = os.environ.get("LEAD_SH", os.path.join(BUS, "claude-lead.sh"))
        if not (os.path.isfile(lead) and os.access(lead, os.X_OK)):
            return True, "The nudge is posted. The watchdog will pick it up within a couple of minutes."
        prio = os.path.join(ST, "boss-priority")
        before = len(lead_starts())
        try:
            os.makedirs(ST, exist_ok=True)
            with open(prio, "w") as f:
                f.write(NUDGE_TEXT + "\n")
            subprocess.run([lead], env=dict(os.environ, LEAD_BOSS_KICK="1"), stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        except Exception as e:
            log("nudge lead failed: " + type(e).__name__)
        finally:
            try:
                os.remove(prio)
            except OSError:
                pass
        if len(lead_starts()) > before:
            return True, "Started a new lead job right away."
        now = now_dt()
        used = sum(1 for s in lead_starts() if s[0] == now.strftime("%Y-%m-%d"))
        mx = lead_max()
        why = pause_reasons(current_pause(now, used, mx, disk_free_gb()), mx)
        return True, "The nudge is posted. No new job started: " + (why[0] if why else "a lead job is already running.")


# ---------- voice call, step 2: one free model, one short spoken reply ----------
def voice_prompt(text):
    """The prompt sent to free-ask.sh for one spoken caption: short on purpose."""
    return "Answer in 1 to 3 short sentences, in plain spoken English with no markdown.\nQuestion: " + text


def short_reply(text):
    """First 3 sentences of a model answer, plain and speakable, or "" if nothing usable."""
    text = re.sub(r"<think[^>]*>.*?</think\s*>", " ", text or "", flags=re.I | re.S)
    text = re.sub(r"<think[^>]*>.*$", " ", text, flags=re.I | re.S)
    text = " ".join(text.split()).strip()
    parts = [p.strip() for p in re.findall(r"[^.!?]*[.!?]+|[^.!?]+", text) if p.strip()]
    out = " ".join(parts[:3]).strip()
    if len(out) > VOICE_MAX_REPLY:
        out = out[:VOICE_MAX_REPLY].rsplit(" ", 1)[0].rstrip() + "."
    return out


def voice_ask(text):
    """Caption text -> short reply from free-ask.sh (one model answers), or None. Never raises.

    The prompt and the reply are never logged; only the failure kind is."""
    try:
        r = subprocess.run(["/bin/zsh", FREE_ASK_SH], input=voice_prompt(text) + "\n",
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           text=True, timeout=VOICE_TIMEOUT, env=dict(os.environ, BUS=BUS))
    except Exception as e:
        log("voice-ask failed: " + type(e).__name__)
        return None
    if r.returncode != 0:
        log("voice-ask failed: exit %d" % r.returncode)
        return None
    return short_reply(r.stdout) or None


# ---------- HTTP ----------
def read_page(name):
    with open(os.path.join(HERE, name), "rb") as f:
        return f.read()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "warroom"
    sys_version = ""
    timeout = 60

    # logging: method + path + status only
    def log_request(self, code="-", size="-"):
        log("%s %s %s" % (self.command, urlsplit(self.path).path[:100], code))

    def log_error(self, fmt, *args):
        log("error " + (fmt % args if args else fmt)[:100])

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype, headers=None, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "connect-src 'self'; img-src 'self' data:; manifest-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for k, v in (headers or []):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, obj, headers=None):
        self._send(code, json.dumps(obj).encode(), "application/json; charset=utf-8", headers)

    def _page(self, name, code=200):
        try:
            self._send(code, read_page(name), "text/html; charset=utf-8")
        except OSError:
            self._json(500, {"error": "page missing"})

    def _cookie(self, name):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def _authed(self):
        pw = read_password()
        if not pw:
            return True  # no password file: local tests only
        return check_session(self._cookie(COOKIE), pw)

    def _drain(self):
        """Read and discard the request body before ANY reply, so a kept-alive connection stays in sync.
        A body that is too big or has no usable length: answer, then close the connection."""
        self._raw = b""
        self._too_big = False
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY or self.headers.get("Transfer-Encoding"):
            self._too_big = True
            self.close_connection = True
        elif n:
            self._raw = self.rfile.read(n)

    def _body_json(self):
        if self._too_big:
            self._json(413, {"error": "Message too big."})
            return None
        try:
            obj = json.loads(self._raw.decode("utf-8", "replace") or "{}")
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        self._json(400, {"error": "Bad request."})
        return None

    def _static(self, path):
        name, ctype = STATIC[path]
        try:
            body = read_page(name)
        except OSError:
            return self._json(404, {"error": "Not found."})
        self._send(200, body, ctype, cache="public, max-age=3600")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self._drain()
        u = urlsplit(self.path)
        path = u.path
        if path in ("/login-page", "/login.html"):
            return self._page("login.html")
        if path in STATIC:
            return self._static(path)
        if not self._authed():
            if path.startswith("/api/"):
                return self._json(401, {"error": "Please sign in."})
            return self._page("login.html")
        if path in ("/", "/index.html"):
            return self._page("index.html")
        if path == "/api/log":
            q = parse_qs(u.query)
            try:
                n = max(1, min(500, int(q.get("n", ["200"])[0])))
            except ValueError:
                n = 200
            try:
                size = os.path.getsize(WARROOM)
            except OSError:
                size = 0
            since = q.get("since", [None])[0]
            if since is not None and since == str(size):
                return self._json(200, {"unchanged": True, "size": size})
            lines = tail_lines(WARROOM, n)
            return self._json(200, {"lines": lines, "size": size})
        if path == "/api/overview":
            return self._json(200, build_overview())
        if path == "/api/presets":
            d = setup_json(["--presets-json"])
            return self._json(200 if d else 500, d or {"error": "Could not read teams."})
        if path == "/api/setup":
            d = setup_json(["--setup-json"])
            return self._json(200 if d else 500, d or {"error": "Could not read the team."})
        if path == "/api/progress":
            try:
                n = max(1, min(100, int(parse_qs(u.query).get("n", ["40"])[0])))
            except ValueError:
                n = 40
            return self._json(200, {"items": classify_progress(tail_lines(WARROOM, 400), n)})
        if path == "/api/plan":
            try:
                with open(PLAN, errors="replace") as f:
                    banner, items = parse_plan(f.read(100000))
                updated = time.strftime("%H:%M", time.localtime(os.path.getmtime(PLAN)))
            except OSError:
                banner, items, updated = "", [], None
            return self._json(200, {"banner": banner, "items": items, "updated": updated})
        self._json(404, {"error": "Not found."})

    def do_POST(self):
        self._drain()
        path = urlsplit(self.path).path
        if self.headers.get("X-Requested-With") != "warroom":
            return self._json(403, {"error": "Forbidden."})
        if path == "/login":
            return self._login()
        if not self._authed():
            return self._json(401, {"error": "Please sign in."})
        if path not in ("/api/post", "/api/cmd", "/api/control", "/api/preset", "/api/keys", "/api/voice-ask"):
            return self._json(404, {"error": "Not found."})
        body = self._body_json()
        if body is None:
            return
        if path == "/api/preset":
            pid = body.get("id")
            if pid not in PRESET_IDS:
                return self._json(400, {"error": "Unknown team."})
            args = ["--preset", pid, "--json"]
            if body.get("dry_run"):
                args.append("--dry-run")
            d = setup_json(args)
            if not d or not d.get("ok"):
                return self._json(400, d or {"error": "Could not apply the team."})
            return self._json(200, d)
        if path == "/api/keys":
            name, value = body.get("name"), body.get("value")
            if name not in KEY_NAMES:
                return self._json(400, {"error": "Unknown key name."})
            if not isinstance(value, str) or not value.strip() or len(value) > 4000:
                return self._json(400, {"error": "Nothing to save."})
            d = setup_json(["--set-key", name, "--json"], stdin_text=value + "\n", timeout=10)
            if not d or not d.get("ok"):
                return self._json(400, {"error": "Could not save the key."})
            return self._json(200, {"ok": True, "name": name, "status": "set"})
        if path == "/api/control":
            act = body.get("action")
            if act not in ("nudge", "pause", "resume"):
                return self._json(400, {"error": "Unknown action."})
            ok, msg = do_control(act)
            return self._json(200, {"ok": ok, "message": msg})
        if path == "/api/voice-ask":
            text = body.get("text")
            text = clean_text(text) if isinstance(text, str) else ""
            if not text:
                return self._json(400, {"error": "Nothing to send."})
            reply = voice_ask(text)
            if not reply:
                return self._json(502, {"error": "The free model did not answer. Try again."})
            return self._json(200, {"reply": reply})
        if path == "/api/cmd":
            text = run_cmd(body.get("cmd")) if isinstance(body.get("cmd"), str) else None
            if text is None:
                return self._json(400, {"error": "Unknown command."})
            return self._json(200, {"text": text})
        text = body.get("text")
        text = clean_text(text) if isinstance(text, str) else ""
        if not text:
            return self._json(400, {"error": "Nothing to send."})
        if not post_boss(text):
            return self._json(500, {"error": "Could not post to the war room."})
        self._json(200, {"ok": True})

    def _login(self):
        pw = read_password()
        if not pw:
            return self._json(200, {"ok": True})
        if rate_limited():
            return self._json(429, {"error": "Too many tries. Wait a minute and try again."},
                              [("Retry-After", str(FAIL_WINDOW))])
        body = self._body_json()
        if body is None:
            return
        given = body.get("password")
        given = given.strip() if isinstance(given, str) else ""
        if not hmac.compare_digest(given.encode(), pw.encode()):
            note_fail()
            return self._json(401, {"error": "Wrong password."})
        flags = "HttpOnly; SameSite=Strict; Path=/; Max-Age=%d" % SESSION_SECS
        if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https":
            flags += "; Secure"
        self._json(200, {"ok": True}, [("Set-Cookie", "%s=%s; %s" % (COOKIE, make_session(pw), flags))])


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(port):
    return Server((HOST, port), Handler)


def parse_port(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise ValueError("port out of range")
    return port


def main():
    os.makedirs(STATE, exist_ok=True)
    value = os.environ.get("WEBUI_PORT", str(DEFAULT_PORT))
    try:
        port = parse_port(value)
    except ValueError:
        message = f"Bad WEBUI_PORT {value!r}; expected a port from 1 to 65535."
        log(message)
        print(message, file=sys.stderr)
        return 2
    lock = open(os.path.join(STATE, "server.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # already running
    try:
        srv = make_server(port)
    except OSError:
        return 0  # port in use: exit quietly
    get_secret()
    threading.Thread(target=refresher, daemon=True).start()
    pidf = os.path.join(STATE, "server.pid")
    with open(pidf, "w") as f:
        f.write(str(os.getpid()))
    log("started (pid %d) on %s:%d" % (os.getpid(), HOST, srv.server_address[1]))
    if not read_password():
        log("NO PASSWORD FILE: running without login (local tests only)")
    signal.signal(signal.SIGTERM, lambda *a: threading.Thread(target=srv.shutdown, daemon=True).start())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    log("stopping")
    try:
        os.remove(pidf)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
