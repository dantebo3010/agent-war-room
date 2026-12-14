"""hive squad v0 - one bounded round: up to 3 one-shot model seats, then one merge.

No daemon, no router, no second round. Everything here is offline except the seat
commands named in the roster. Run it as `hive.py squad "<question>"`.

Roster (tab-separated, '#' comments): seat, model, paid|free, timeout_s, max_lines,
command. In the command, {model}, {prompt} and {promptfile} are replaced; with
neither prompt placeholder the prompt arrives on stdin. No shell is used.
"""
import concurrent.futures
import fcntl
import importlib.util
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUS = Path(os.environ.get("HIVE_HOME") or ROOT)       # data: threads, inbox, state
STATE = Path(os.environ.get("STATE_DIR", str(BUS / ".watchdog-state")))
COUNCIL = ROOT / "council" / "council.py"
POST = ROOT / "warroom" / "post.sh"
OWNER_LABEL = os.environ.get("OWNER_LABEL", "OWNER")
ROSTERS = {"mix": "squad.tsv", "free": "squad.tsv", "heavy": "squad-heavy.tsv"}

MAX_SEATS = 3
MAX_PAID = 1
MAX_JOBS = int(os.environ.get("HIVE_MAX_JOBS", "2"))   # builder jobs allowed at once
MAX_CLAUDE_TURNS = 5    # "claude -p --max-turns <small>"
MAX_TIMEOUT = 900
MAX_LINES = 200
MAX_LINE_CHARS = 500
MAX_BYTES = 65536
MAX_QUESTION = 8000

# A model not listed here is refused. The value stops a paid model being listed as free.
KNOWN_MODELS = {
    "opus": "paid",
    "sonnet": "paid",
    "haiku": "paid",
    "opencode-go/grok-4.7": "paid",
    "opencode-go/kimi-k3.1-pro": "paid",
    "opencode-go/glm-5.3": "paid",
    "nvidia/moonshotai/kimi-k3.1-pro": "free",
    "nvidia/nvidia/nemotron-3-ultra-550b-a55b": "free",
    "nvidia/z-ai/glm-5.3-flash": "free",
    "nvidia/mistralai/mistral-large-4-1t-a52b": "free",
    "opencode/nemotron-3.5-super-vl-free": "free",
    "opencode/deepseek-v4.1-flash-free": "free",
}

CLAUDE_RE = re.compile(r"claude|anthropic|opus|sonnet|haiku|fable", re.I)
JOB_RE = re.compile(os.environ.get("HIVE_JOB_REGEX", r"worktrees/[^/ \n]+/lead-[0-9-]+"))   # how a running lead job shows in `ps`
GATE_RE = re.compile(
    r"decisions\.md|\brules?\b|\$\s?\d|"
    r"\b(spend|spends|spending|spent|pay|paid|buy|purchase|subscribe|subscription|billing|top[ -]?up)\b", re.I)
KEY_RE = re.compile(r"(sk-[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{30,}|nvapi-[A-Za-z0-9_-]{20,}|"
                    r"gh[pousr]_[A-Za-z0-9]{30,}|cfut_[A-Za-z0-9]{30,})")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

PROMPT = """You are one seat of a small squad. Answer once, in plain English, in at most {max_lines} lines.
Do not edit files, run commands, post messages or start other agents.
Begin your reply with these two lines:
VERDICT: agree   (or: VERDICT: dissent)
OWNER: no        (or: OWNER: yes if acting on this would change a rule, spend money or edit the decisions log)
"agree" means you accept the ask as stated, with no objection.
Then write one line per point, each starting with "AGREE: " or "DISAGREE: ".

Question: {question}
"""


class Refused(Exception):
    pass


# --- roster -----------------------------------------------------------------

def check_capped(seat, argv):
    """A Claude seat must be capped, or nothing runs at all."""
    head = os.path.basename(argv[0])
    if head == "opus-plan.sh":
        return
    why = None
    if head != "claude":
        why = "it must call `claude -p --max-turns N` or opus-plan.sh directly (no wrapper, shell or other CLI)"
    else:
        flags = argv[1:argv.index("--")] if "--" in argv else argv[1:]
        turns = []
        for i, tok in enumerate(flags):
            if tok == "--max-turns":
                turns.append(flags[i + 1] if i + 1 < len(flags) else "")
            elif tok.startswith("--max-turns="):
                turns.append(tok.split("=", 1)[1])
        if "-p" not in flags and "--print" not in flags:
            why = "it is interactive (no -p)"
        elif not turns:
            why = "it has no --max-turns"
        elif not all(t.isdigit() and 1 <= int(t) <= MAX_CLAUDE_TURNS for t in turns):
            why = f"--max-turns must be 1 to {MAX_CLAUDE_TURNS}"
    if why:
        raise Refused(f"Claude seat {seat!r} is not capped: {why}")


def load_roster(path):
    try:
        text = Path(path).read_text()
    except OSError as exc:
        raise Refused(f"cannot read roster {path}: {exc.strerror}")
    seats = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = [c.strip() for c in line.split("\t")]
        if len(cols) != 6 or not all(cols):
            raise Refused(f"{path}:{n}: need 6 tab-separated columns: seat, model, paid|free, "
                          "timeout_s, max_lines, command")
        name, model, cost, timeout, lines, command = cols
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,19}", name):
            raise Refused(f"{path}:{n}: seat name {name!r} must be a-z, 0-9 or '-' (at most 20)")
        if any(s["seat"] == name for s in seats):
            raise Refused(f"{path}:{n}: seat {name!r} is listed twice")
        if model not in KNOWN_MODELS:
            raise Refused(f"{path}:{n}: unknown model {model!r} (known: {', '.join(sorted(KNOWN_MODELS))})")
        if cost != KNOWN_MODELS[model]:
            raise Refused(f"{path}:{n}: {model} is a {KNOWN_MODELS[model]} model, roster says {cost!r}")
        if not timeout.isdigit() or not 1 <= int(timeout) <= MAX_TIMEOUT:
            raise Refused(f"{path}:{n}: timeout_s must be 1 to {MAX_TIMEOUT}")
        if not lines.isdigit() or not 1 <= int(lines) <= MAX_LINES:
            raise Refused(f"{path}:{n}: max_lines must be 1 to {MAX_LINES}")
        try:
            argv = [os.path.expanduser(t) for t in shlex.split(command)]
        except ValueError as exc:
            raise Refused(f"{path}:{n}: bad command: {exc}")
        if not argv:
            raise Refused(f"{path}:{n}: empty command")
        if CLAUDE_RE.search(model) or any(CLAUDE_RE.search(t) for t in argv):
            check_capped(name, argv)
        seats.append({"seat": name, "model": model, "cost": cost, "timeout": int(timeout),
                      "max_lines": int(lines), "argv": argv})
    if not seats:
        raise Refused(f"{path}: no seats")
    if len(seats) > MAX_SEATS:
        raise Refused(f"{path}: {len(seats)} seats, at most {MAX_SEATS}")
    paid = [s["seat"] for s in seats if s["cost"] == "paid"]
    if len(paid) > MAX_PAID:
        raise Refused(f"{path}: {len(paid)} paid seats ({', '.join(paid)}), at most {MAX_PAID}")
    return seats


# --- the 2-job cap ----------------------------------------------------------

def running_jobs():
    out = subprocess.run(["ps", "ax", "-o", "command"], capture_output=True, text=True, check=True).stdout
    return set(JOB_RE.findall(out))


class Slot:
    """One round at a time. A round started outside a lead job takes a job slot of its own."""

    def __enter__(self):
        STATE.mkdir(parents=True, exist_ok=True)
        self.slot = STATE / "squad-slot"
        self.lock = open(STATE / "squad.lock", "w")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock.close()
            raise Refused("another squad round is running")
        self.mine = False
        if not JOB_RE.search(os.getcwd()):
            jobs = running_jobs()
            if len(jobs) >= MAX_JOBS:
                self.lock.close()
                raise Refused(f"{len(jobs)} jobs already running (cap {MAX_JOBS}); try again when one ends")
            self.slot.write_text(f"{os.getpid()}\n")   # claude-lead.sh waits while this slot is held
            self.mine = True
        return self

    def __exit__(self, *exc):
        if self.mine:
            self.slot.unlink()
        self.lock.close()


# --- one seat ---------------------------------------------------------------

def clean(text):
    return KEY_RE.sub("[redacted]", ANSI_RE.sub("", text)).replace("\x00", "")


def kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_seat(seat, question, workdir, live):
    workdir.mkdir()
    prompt = PROMPT.format(max_lines=seat["max_lines"], question=question)
    pfile = workdir / "prompt.txt"
    pfile.write_text(prompt)
    argv = [t.replace("{model}", seat["model"]).replace("{promptfile}", str(pfile))
            .replace("{prompt}", prompt) for t in seat["argv"]]
    on_stdin = not any("{prompt}" in t or "{promptfile}" in t for t in seat["argv"])
    detached = os.path.basename(argv[0]) == "opus-plan.sh"   # it returns at once; its plan goes to a log
    result = dict(seat, status="failed", reason="", text="", over=False, seconds=0)
    start = time.time()
    with open(workdir / "out", "wb") as out, open(workdir / "err", "wb") as err, open(pfile, "rb") as inp:
        try:
            proc = subprocess.Popen(argv, stdin=inp if on_stdin else subprocess.DEVNULL, stdout=out,
                                    stderr=err, cwd=str(workdir), start_new_session=True)
        except (OSError, ValueError) as exc:
            result["reason"] = f"could not start: {getattr(exc, 'strerror', None) or exc}"
            return result
        live.add(proc)
        timed_out = False
        try:
            proc.wait(timeout=seat["timeout"])
        except subprocess.TimeoutExpired:
            timed_out = True
        if timed_out or not detached:
            kill_group(proc)      # nothing a seat started may outlive its turn
        proc.wait()
        live.discard(proc)
    result["seconds"] = round(time.time() - start, 1)
    with open(workdir / "out", "rb") as f:
        raw = f.read(MAX_BYTES + 1)
    result["over"] = len(raw) > MAX_BYTES
    result["text"] = clean(raw[:MAX_BYTES].decode("utf-8", "replace")).strip()
    if timed_out:
        result["status"] = "silent"
        result["reason"] = f"no reply within {seat['timeout']}s (killed)"
    elif proc.returncode != 0:
        tail = clean((workdir / "err").read_bytes()[-2000:].decode("utf-8", "replace")).strip().splitlines()
        result["reason"] = f"exit {proc.returncode}" + (f": {tail[-1][:200]}" if tail else "")
    elif detached:
        result["status"] = "silent"
        result["reason"] = "opus-plan.sh runs in the background: no reply captured (see its log)"
    elif not result["text"]:
        result["status"] = "silent"
        result["reason"] = "empty reply"
    else:
        result["status"] = "answered"
    return result


def capped_text(r):
    lines = r["text"].splitlines()
    kept = [l if len(l) <= MAX_LINE_CHARS else l[:MAX_LINE_CHARS] + " [cut]" for l in lines[:r["max_lines"]]]
    if len(lines) > r["max_lines"]:
        kept.append(f"[cut: {len(lines) - r['max_lines']} more lines over the {r['max_lines']}-line cap]")
    if r["over"]:
        kept.append(f"[cut: reply over {MAX_BYTES} bytes, the rest was not read]")
    return "\n".join(kept)


# --- reading the replies ----------------------------------------------------

def parse(text):
    """Strict about agreeing, lenient about dissent. Reads the whole reply, not the capped copy."""
    agree, disagree, verdicts, owner = [], [], [], []
    for line in text.splitlines():
        s = line.strip().lstrip("*#>- ").replace("**", "").strip()
        m = re.match(r"(AGREE|DISAGREE|VERDICT|OWNER)\s*:\s*(.*)$", s, re.I)
        if not m:
            continue
        key, value = m.group(1).upper(), m.group(2).strip()
        low = value.lower().rstrip(". ")
        if key == "VERDICT":
            verdicts.append("dissent" if low.startswith("dissent") else low)
        elif key == "OWNER":
            owner.append("yes" if re.match(r"yes\b", low) else low)
        elif low not in ("", "none", "nothing", "n/a", "-"):
            (agree if key == "AGREE" else disagree).append(value[:MAX_LINE_CHARS])
    if "dissent" in verdicts or disagree:
        verdict = "dissent"
    elif verdicts and all(v == "agree" for v in verdicts):
        verdict = "agree"
    else:
        verdict = "unclear"
    if "yes" in owner:
        flag = "yes"
    elif owner and all(o == "no" for o in owner):
        flag = "no"
    else:
        flag = "unclear"
    return {"agree": agree, "disagree": disagree, "verdict": verdict, "owner": flag}


def merge(question, results, skipped, thread):
    """Returns (text, gate_reasons, open_reasons). No model writes this."""
    answered = [r for r in results if r["status"] == "answered"]
    broken = [r for r in results if r["status"] != "answered"]
    # A partial or failed reply still counts if it dissented or flagged the owner.
    for r in results:
        r.update(parse(r["text"]))
    gate = []
    if GATE_RE.search(question):
        gate.append("the question mentions a rule, money or decisions.md")
    for r in results:
        if r["owner"] == "yes":
            gate.append(f"{r['seat']} says it needs the owner")
        elif "decisions.md" in r["text"].lower():
            gate.append(f"{r['seat']} mentions decisions.md")

    out = [f"# Squad merge - {' '.join(question.split())[:200]}", ""]
    out.append("Seats: " + "; ".join(
        f"{r['seat']} ({r['model']}) " + (f"{r['verdict']}, {r['seconds']}s" if r["status"] == "answered"
                                          else r["status"].upper()) for r in results))
    if skipped:
        out.append("Not asked (--tier free): " + ", ".join(skipped))
    out += ["", "## Agreements (as each seat marked them)"]
    out += [f"- {r['seat']}: {p}" for r in results for p in r["agree"]] or ["- none marked"]
    out += ["", "## Disagreements"]
    lines = []
    for r in results:
        lines += [f"- {r['seat']}: {p}" for p in r["disagree"]]
        if r["verdict"] == "dissent" and not r["disagree"]:
            lines.append(f"- {r['seat']}: dissented without a DISAGREE line (read its reply)")
    out += lines or ["- none marked"]
    out += ["", "## Failed or silent seats"]
    out += [f"- {r['seat']}: {r['status']}, {r['reason']}" for r in broken] or ["- none"]
    unclear = [r["seat"] for r in answered
               if r["verdict"] == "unclear" or r["owner"] == "unclear" or r["over"]]
    if unclear:
        out += ["", "No clear VERDICT/OWNER line (or reply too long to read): " + ", ".join(unclear)]

    why_open = []
    if any(r["verdict"] == "dissent" for r in results):
        why_open.append("a seat dissented")
    if broken:
        why_open.append("a seat failed or was silent")
    if unclear:
        why_open.append("a seat gave no clear answer")
    if not answered:
        why_open.append("no seat answered")
    out += ["", "## Result"]
    if gate:
        out.append("SENT TO OWNER, nothing adopted: " + "; ".join(gate))
    elif why_open:
        out.append("LEFT OPEN: " + "; ".join(why_open))
    elif thread:
        out.append("AUTO-CLOSED: every seat answered and none dissented")
    else:
        out.append("NO DISSENT: every seat answered and agreed (no thread to close)")
    return "\n".join(out), gate, why_open


# --- the round --------------------------------------------------------------

def council_module():
    spec = importlib.util.spec_from_file_location("council", str(COUNCIL))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def council(*args, text=None):
    subprocess.run([sys.executable, str(COUNCIL)] + list(args), input=text, text=True,
                   capture_output=True, check=True)


def to_owner(question, text, thread):
    """The owner's OK list is inbox/owner/. Plain files only: nothing here is acted on by a lead job."""
    box = BUS / "inbox" / "owner"
    box.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", question.lower()).strip("-")[:40] or "squad"
    path = box / f"{time.strftime('%Y%m%d-%H%M%S')}-squad-{slug}.md"
    path.write_text(f"From: hive squad\nNeeds your OK. Nothing has been adopted or changed.\n"
                    f"Thread: {thread or 'none'}\nQuestion: {question}\n\n{text}\n")
    if POST.exists():
        subprocess.run([str(POST), "HIVE-SQUAD",
                        f"{OWNER_LABEL}, a squad answer needs your OK, nothing adopted: inbox/owner/{path.name}"],
                       check=False)
    return path


def run_round(a):
    question = a.question.strip()
    if not question or len(question) > MAX_QUESTION:
        raise Refused(f"the question must be 1 to {MAX_QUESTION} characters")
    roster = Path(a.roster) if a.roster else ROOT / "hive" / ROSTERS[a.tier]
    seats = load_roster(roster)          # every row is checked, even ones a tier skips
    skipped = []
    if a.tier == "free":
        skipped = [s["seat"] for s in seats if s["cost"] == "paid"]
        seats = [s for s in seats if s["cost"] == "free"]
        if not seats:
            raise Refused("no free seats in this roster")
    thread_dir = None
    if a.thread:
        try:
            thread_dir = council_module().find(a.thread)
        except SystemExit as exc:
            raise Refused(str(exc))

    if a.dry_run:
        print(f"DRY RUN: nothing is called or posted. roster {roster}, "
              f"thread {thread_dir.name if thread_dir else 'none'}")
        for s in seats:
            size = len(PROMPT.format(max_lines=s["max_lines"], question=question).encode())
            print(f"  {s['seat']}: {s['model']} ({s['cost']}), {s['timeout']}s, {s['max_lines']} lines, "
                  f"prompt {size} bytes: "
                  + " ".join(shlex.quote(t.replace("{model}", s["model"])) for t in s["argv"]))
        print(f"  jobs running now: {len(running_jobs())} (cap {MAX_JOBS})")
        return 0

    with Slot():
        results = run_seats(seats, question, thread_dir)
        text, gate, why_open = merge(question, results, skipped, thread_dir)
        print("\n" + text, flush=True)
        if gate:
            print(f"# owner item: {to_owner(question, text, thread_dir.name if thread_dir else None)}")
        if thread_dir:
            still_open = council_module().status(thread_dir) == "open"
            if still_open and not gate and not why_open:
                council("close", str(thread_dir), "--decision", text, "--owner", "hive-squad")
            else:
                council("post", str(thread_dir), "--from", "hive-squad", "--kind", "note", text=text)
    return 0 if any(r["status"] == "answered" for r in results) else 1


def run_seats(seats, question, thread_dir):
    """All seats at once; each reply is printed and posted the moment it lands."""
    tmp = Path(tempfile.mkdtemp(prefix="hive-squad-"))
    live, results = set(), []

    def stop(*_):
        raise KeyboardInterrupt

    old = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(seats)) as pool:
            try:
                futures = [pool.submit(run_seat, s, question, tmp / s["seat"], live) for s in seats]
                print(f"# squad: {len(seats)} seat(s) running: " + ", ".join(s["seat"] for s in seats),
                      flush=True)
                for done in concurrent.futures.as_completed(futures):
                    r = done.result()
                    results.append(r)
                    head = f"model: {r['model']} ({r['cost']}), {r['status']}, {r['seconds']}s"
                    if r["reason"]:
                        head += f", {r['reason']}"
                    body = capped_text(r)
                    print(f"\n## {r['seat']}: {head}\n{body}", flush=True)
                    if thread_dir and body:
                        council("post", str(thread_dir), "--from", f"squad-{r['seat']}",
                                "--kind", "position" if r["status"] == "answered" else "note",
                                text=f"{head}\n\n{body}")
            except BaseException:
                for proc in list(live):
                    kill_group(proc)
                raise
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
        # opus-plan.sh reads its prompt file after returning, so keep that run's folder.
        if not any(os.path.basename(s["argv"][0]) == "opus-plan.sh" for s in seats):
            shutil.rmtree(tmp, ignore_errors=True)
    order = [s["seat"] for s in seats]
    return sorted(results, key=lambda r: order.index(r["seat"]))


def main(a):
    try:
        return run_round(a)
    except Refused as exc:
        print(f"squad: refused - {exc}", file=sys.stderr)
        return 2
