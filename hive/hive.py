#!/usr/bin/env python3
"""hive - one harness-agnostic entry point for the war room hive.

Wraps the pieces that already exist so any agent, in any harness (OpenCode,
Claude Code, Gemini CLI, Codex, a plain shell), uses one command:

  hive search "<query>" [--limit N]      shared memory database (brain: SQLite FTS5 over plain files)
  hive remember --to decisions --text "..." --source "..."
  hive status                           open meeting threads and the latest feed line
  hive read [--thread T] [--tail N]      a meeting thread's entries (council)
  hive say "<text>" [--thread T] [--as NAME] [--kind note] [--refs 0001,0002] [--dry-run]
  hive meet --topic "..." [--open] [--dry-run]
                                        plan a meeting (format/stacks from the brain + playbook),
                                        or open it as a council thread with the agenda
  hive session --list [--limit N]        recent OpenCode sessions
  hive session <id-or-prefix> [--grep TEXT] [--tail N] [--tools] [--full]
                                        another session's transcript, read-only from the local DB
  hive session --find "text" [--tools]   search text across every OpenCode session
  hive watch <id-or-prefix> [--seconds N] [--interval S] [--back K] [--tools] [--grep TEXT]
                                        follow another session live: new text and tool lines
                                        as they appear (read-only, local DB; Ctrl-C stops)
  hive tell <id-or-prefix> "<text>" [--timeout N] [--no-wait]
                                        send a message into another session (opencode run -s)
                                        and stream its reply; --no-wait only delivers
  hive brief [--no-prs] [--full]        one screen: what is running, what needs the owner,
                                        open threads, PRs, recent decisions, disk
  hive squad "<question>" [--thread T] [--tier mix|free|heavy] [--roster FILE] [--dry-run]
                                        ask up to 3 model seats once, in parallel (hive/squad.tsv,
                                        heavy: squad-heavy.tsv), then merge: agreements, every
                                        disagreement, every failed or silent seat. With --thread,
                                        replies are appended as they land and the thread closes only
                                        if every seat answered and agreed. Anything about a rule,
                                        money or decisions.md goes to inbox/owner/, never adopted.
                                        Refuses: more than 3 seats, 2 paid seats, an unknown model,
                                        an uncapped Claude seat, or a third job over the cap of 2.

Identity: always your own agent name. Set --as or HIVE_NAME (e.g. CLAUDE,
ANTIGRAVITY, OPENCODE). Never post as another agent.

Everything is plain files under HIVE_HOME (default: this repo folder); brain.db is a
rebuildable index. Settings are environment variables, see config.example.sh.
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # the code lives in the repo
BUS = Path(os.environ.get("HIVE_HOME") or ROOT)         # the data (memory, threads, inbox) lives here
BRAIN = ROOT / "brain" / "brain.py"
COUNCIL = ROOT / "council" / "council.py"
MEET = ROOT / "hive" / "meet.py"
FEED = Path(os.environ.get("WARROOM_LOG") or BUS / "warroom" / "WARROOM.log")
OPENCODE_DB = Path(os.environ.get("OPENCODE_DB") or Path.home() / ".local/share/opencode/opencode.db")
# Message types that are bookkeeping, not conversation.
SKIP_TYPES = {"idle", "compaction", "system", "synthetic"}


def run(cmd, dry=False):
    if dry:
        print("DRY RUN:", " ".join(str(c) for c in cmd))
        return 0
    return subprocess.run([str(c) for c in cmd]).returncode


def me():
    name = os.environ.get("HIVE_NAME", "").strip()
    return name or None


def open_threads():
    out = subprocess.run([sys.executable, str(COUNCIL), "list"],
                         capture_output=True, text=True).stdout
    threads = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "open":
            threads.append(parts[0])
    return threads


def latest_thread():
    threads = open_threads()
    if not threads:
        sys.exit("no open council thread; pass --thread (see: hive status)")
    return sorted(threads)[-1]


def cmd_search(a):
    return run([sys.executable, str(BRAIN), "search", a.query, "--limit", a.limit])


def cmd_remember(a):
    return run([sys.executable, str(BRAIN), "remember", "--to", a.to,
                "--text", a.text, "--source", a.source])


def cmd_status(a):
    threads = open_threads()
    print(f"open threads ({len(threads)}):")
    for t in threads:
        print(f"  {t}")
    feed = FEED
    if feed.is_file():
        last = feed.read_text(errors="ignore").splitlines()[-1:]
        for line in last:
            print(f"feed: {line}")
    return 0


def cmd_read(a):
    thread = a.thread or latest_thread()
    cmd = [sys.executable, str(COUNCIL), "show", thread]
    if a.tail:
        cmd += ["--tail", a.tail]
    return run(cmd)


def cmd_say(a):
    name = a.agent or me()
    if not name:
        sys.exit("set --as or HIVE_NAME to your own agent name (never another agent's)")
    thread = a.thread or latest_thread()
    cmd = [sys.executable, str(COUNCIL), "post", thread, "--from", name,
           "--kind", a.kind, "--text", a.text]
    if a.refs:
        cmd += ["--refs", a.refs]
    return run(cmd, dry=a.dry_run)


def cmd_meet(a):
    action = "open" if a.open else "plan"
    cmd = [sys.executable, str(MEET), action, "--topic", a.topic]
    return run(cmd, dry=a.dry_run)


# --- reading other sessions -------------------------------------------------
# OpenCode keeps every session in one local SQLite database. It is opened
# read-only: this never writes to, moves or interrupts another session.

def _db():
    if not OPENCODE_DB.is_file():
        sys.exit(f"no OpenCode database at {OPENCODE_DB}")
    con = sqlite3.connect(f"file:{OPENCODE_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _resolve_session(con, ref):
    row = con.execute("SELECT id, title FROM session_v2 WHERE id = ?", (ref,)).fetchone()
    if row:
        return row
    rows = con.execute(
        "SELECT id, title FROM session_v2 WHERE id LIKE ? ORDER BY time_updated DESC LIMIT 2",
        (ref + "%",)).fetchall()
    if len(rows) == 1:
        return rows[0]
    if not rows:
        sys.exit(f"no session matches {ref!r} (try: hive session --list)")
    sys.exit(f"{ref!r} is ambiguous: " + ", ".join(r["id"] for r in rows))


def _clip(text, limit):
    text = " ".join(text.split()) if "\n" not in text.strip() else text.strip()
    if limit and len(text) > limit:
        return text[:limit].rstrip() + f" ... [{len(text) - limit} chars cut; --full for all]"
    return text


def _messages(con, sid):
    return con.execute("SELECT * FROM session_message WHERE session_id = ? ORDER BY seq",
                       (sid,)).fetchall()


def _parts(con, mid):
    return con.execute("SELECT * FROM session_part WHERE message_id = ? ORDER BY ordinal",
                       (mid,)).fetchall()


def _tool_line(part):
    d = json.loads(part["data"])
    name = d.get("name") or "tool"
    inp = (d.get("state") or {}).get("input") or {}
    hint = ""
    for key in ("command", "query", "path", "url", "pattern", "id", "description", "text"):
        if inp.get(key):
            hint = str(inp[key]).splitlines()[0]
            break
    if not hint and inp:
        hint = json.dumps(inp)[:80]
    return f"[{name}] {hint}"


def _lines(con, msg, tools):
    """(speaker, line) pairs for one message."""
    d = json.loads(msg["data"])
    if msg["type"] == "user":
        text = d.get("text") or (d.get("metadata") or {}).get("displayText") or ""
        return [("USER", line) for line in text.splitlines() if line.strip()]
    out = []
    for p in _parts(con, msg["id"]):
        pd = json.loads(p["data"])
        if pd.get("type") == "text":
            out += [("AGENT", line) for line in (pd.get("text") or "").splitlines() if line.strip()]
        elif pd.get("type") == "tool" and tools:
            out.append(("TOOL ", _tool_line(p)))
    return out


def _show_session(con, sid, title, a):
    msgs = [m for m in _messages(con, sid) if m["type"] not in SKIP_TYPES]
    if a.tail:
        msgs = msgs[-a.tail:]
    needle = a.grep.lower() if a.grep else None
    limit = 0 if a.full else a.chars
    print(f"# {sid}  {title}")
    for m in msgs:
        for speaker, line in _lines(con, m, a.tools):
            if needle and needle not in line.lower():
                continue
            print(f"{speaker}: {_clip(line, limit)}")
    return 0


def _find(con, needle, a):
    n = needle.lower()
    hits = 0
    sessions = con.execute("SELECT id, title FROM session_v2 ORDER BY time_updated DESC").fetchall()
    for s in sessions:
        found = []
        for m in _messages(con, s["id"]):
            if m["type"] in SKIP_TYPES:
                continue
            for speaker, line in _lines(con, m, a.tools):
                if n in line.lower():
                    found.append(f"{speaker.strip()}: {_clip(line, 160)}")
        if found:
            hits += 1
            print(f"\n## {s['id']}  {s['title']}")
            for line in found[:a.limit]:
                print("  " + line)
    if not hits:
        print(f"no session contains {needle!r}")
        return 1
    return 0


def cmd_session(a):
    con = _db()
    if a.list:
        rows = con.execute("SELECT id, title, time_updated FROM session_v2 "
                           "ORDER BY time_updated DESC LIMIT ?", (a.limit,)).fetchall()
        for r in rows:
            ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["time_updated"] / 1000))
            print(f"{r['id']}  {ts}  {r['title']}")
        return 0
    if a.find:
        return _find(con, a.find, a)
    if not a.session:
        sys.exit("pass a session id, or --list / --find (see: hive session --help)")
    row = _resolve_session(con, a.session)
    return _show_session(con, row["id"], row["title"], a)


def _print_part(p, a, needle):
    pd = json.loads(p["data"])
    limit = 0 if a.full else a.chars
    lines = []
    if pd.get("type") == "text":
        speaker = "USER" if p["mtype"] == "user" else "AGENT"
        lines = [(speaker, line) for line in (pd.get("text") or "").splitlines() if line.strip()]
    elif pd.get("type") == "tool" and a.tools:
        lines = [("TOOL ", _tool_line(p))]
    for speaker, line in lines:
        if needle and needle not in line.lower():
            continue
        print(f"{speaker}: {_clip(line, limit)}", flush=True)


def cmd_watch(a):
    """Follow a session live: poll the read-only DB and print new parts."""
    con = _db()
    row = _resolve_session(con, a.session)
    sid, title = row["id"], row["title"]
    needle = a.grep.lower() if a.grep else None
    print(f"# watching {sid}  {title}  ({a.seconds}s; Ctrl-C stops)", flush=True)
    if a.back:
        for m in [m for m in _messages(con, sid) if m["type"] not in SKIP_TYPES][-a.back:]:
            for speaker, line in _lines(con, m, a.tools):
                if not needle or needle in line.lower():
                    print(f"{speaker}: {_clip(line, 0 if a.full else a.chars)}", flush=True)
    cursor = con.execute("SELECT COALESCE(MAX(time_created), 0) FROM session_part "
                         "WHERE session_id = ?", (sid,)).fetchone()[0]
    seen = {(r["message_id"], r["ordinal"]) for r in con.execute(
        "SELECT message_id, ordinal FROM session_part WHERE session_id = ? AND time_created >= ?",
        (sid, cursor))}
    con.close()
    deadline = time.time() + a.seconds
    try:
        while time.time() < deadline:
            time.sleep(a.interval)
            con = _db()
            rows = con.execute(
                "SELECT p.*, m.type AS mtype FROM session_part p "
                "JOIN session_message m ON m.id = p.message_id "
                "WHERE p.session_id = ? AND p.time_created >= ? "
                "ORDER BY p.time_created, p.ordinal LIMIT 500", (sid, cursor)).fetchall()
            con.close()
            for p in rows:
                key = (p["message_id"], p["ordinal"])
                if key in seen:
                    continue
                seen.add(key)
                cursor = max(cursor, p["time_created"])
                _print_part(p, a, needle)
    except KeyboardInterrupt:
        pass
    print("# watch window ended", flush=True)
    return 0


def cmd_tell(a):
    """Send a message into another session and stream its reply."""
    con = _db()
    row = _resolve_session(con, a.session)
    con.close()
    sid = row["id"]
    if sid == os.environ.get("OPENCODE_SESSION_ID"):
        sys.exit("refusing to tell into the session that runs this command")
    cmd = [os.environ.get("OPENCODE_CMD", "opencode"), "run", "-s", sid, a.text]
    print(f"# telling {sid} ({row['title']}): {a.text}", flush=True)
    if a.no_wait:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        print("# delivered in the background; no reply will be shown")
        return 0
    try:
        return subprocess.run(cmd, timeout=a.timeout).returncode
    except subprocess.TimeoutExpired:
        print(f"# no reply within {a.timeout}s; the message was sent and the session keeps working")
        return 1


def _out(cmd, limit=4):
    try:
        text = subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line for line in text.splitlines() if line.strip()][:limit]


def cmd_brief(a):
    """One screen: what is running, what needs the owner, open threads, PRs, decisions, disk."""
    print(f"# hive brief  {time.strftime('%Y-%m-%d %H:%M')}")
    nxt = BUS / "NEXT.md"
    if nxt.is_file():
        for line in nxt.read_text(errors="replace").splitlines():
            if line.startswith("**ONE next thing:**"):
                print("\n## one next thing\n  " + line.split(":**", 1)[1].strip())
                break
    procs = [l for l in _out(["pgrep", "-fl", "watchdog.sh|claude-lead|model-fallback-job"], 12)
             if "/bin/sh" not in l]
    print(f"\n## running ({len(procs)} processes)")
    for line in procs:
        print("  " + line.split(" ", 1)[-1][:110].replace(str(Path.home()), "~"))
    owner_box = BUS / "inbox" / "owner"
    queue = sorted(p.name for p in owner_box.glob("*.md")) if owner_box.is_dir() else []
    print(f"\n## owner queue ({len(queue)} waiting)")
    for name in queue[-6:]:
        print("  " + name[:120])
    threads = open_threads()
    print(f"\n## open council threads ({len(threads)}, cap 2)")
    for t in threads:
        print("  " + t)
    if not a.no_prs:
        print("\n## open PRs" + ("" if os.environ.get("HIVE_PR_REPOS") else " (set HIVE_PR_REPOS to list some)"))
        for repo in os.environ.get("HIVE_PR_REPOS", "").split():   # "owner/name owner/name"
            prs = _out(["gh", "pr", "list", "--repo", repo, "--state", "open",
                        "--json", "number,title", "--jq", '.[]|"#\\(.number) \\(.title)"'], 4)
            for pr in prs:
                print(f"  {repo} {pr[:100]}")
    decisions = BUS / "memory" / "decisions.md"
    if decisions.is_file():
        tail = [line for line in decisions.read_text().splitlines() if line.strip()][-3:]
        print("\n## recent decisions")
        for line in tail:
            print("  " + _clip(line, 0 if a.full else 150))
    print("\n## inbox (files per agent; read marks are not tracked)")
    for d in sorted((BUS / "inbox").iterdir()) if (BUS / "inbox").is_dir() else []:
        if d.is_dir():
            n = sum(1 for f in d.iterdir() if f.is_file())
            if n:
                print(f"  {d.name}: {n}")
    free = shutil.disk_usage(Path.home()).free / 1e9
    print(f"\n## disk: {free:.1f} GB free")
    feed = FEED
    if feed.is_file():
        last = feed.read_text(errors="replace").splitlines()[-2:]
        print("\n## war room, last lines")
        for line in last:
            print("  " + line[:150])
    return 0


def cmd_squad(a):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import squad   # hive/squad.py
    return squad.main(a)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("search", help="search the shared memory database")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(fn=cmd_search)

    p = sub.add_parser("remember", help="append a sourced entry to memory")
    p.add_argument("--to", required=True, choices=["owner", "vision", "decisions", "open-questions"])
    p.add_argument("--text", required=True)
    p.add_argument("--source", required=True)
    p.set_defaults(fn=cmd_remember)

    p = sub.add_parser("status", help="open threads and the latest feed line")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("read", help="read a meeting thread")
    p.add_argument("--thread")
    p.add_argument("--tail", type=int)
    p.set_defaults(fn=cmd_read)

    p = sub.add_parser("say", help="post to a meeting thread")
    p.add_argument("text")
    p.add_argument("--thread")
    p.add_argument("--as", dest="agent")
    p.add_argument("--kind", default="note",
                   choices=["position", "critique", "help", "steer", "decision", "note"])
    p.add_argument("--refs")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_say)

    p = sub.add_parser("meet", help="plan or open a meeting")
    p.add_argument("--topic", required=True)
    p.add_argument("--open", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_meet)

    p = sub.add_parser("session", help="read another OpenCode session (read-only, local DB)")
    p.add_argument("session", nargs="?", help="session id or unique prefix")
    p.add_argument("--list", action="store_true", help="list recent sessions")
    p.add_argument("--find", help="search text across every session")
    p.add_argument("--grep", help="only show matching lines in this session")
    p.add_argument("--tail", type=int, help="only the last N messages")
    p.add_argument("--tools", action="store_true", help="include tool calls")
    p.add_argument("--full", action="store_true", help="do not truncate long text")
    p.add_argument("--chars", type=int, default=600,
                   help="truncate lines to this many chars (default 600)")
    p.add_argument("--limit", type=int, default=8,
                   help="rows for --list, hits per session for --find")
    p.set_defaults(fn=cmd_session)

    p = sub.add_parser("watch", help="follow another session live (read-only, local DB)")
    p.add_argument("session", help="session id or unique prefix")
    p.add_argument("--seconds", type=int, default=30, help="how long to watch (default 30)")
    p.add_argument("--interval", type=float, default=2.0, help="poll interval (default 2s)")
    p.add_argument("--back", type=int, default=3, help="context messages before following (default 3)")
    p.add_argument("--tools", action="store_true", help="include tool calls")
    p.add_argument("--grep", help="only show matching lines")
    p.add_argument("--full", action="store_true", help="do not truncate long text")
    p.add_argument("--chars", type=int, default=600, help="truncate lines to this many chars")
    p.set_defaults(fn=cmd_watch)

    p = sub.add_parser("tell", help="send a message into another session and stream its reply")
    p.add_argument("session", help="session id or unique prefix")
    p.add_argument("text", help="the message")
    p.add_argument("--timeout", type=int, default=600, help="max seconds to wait for the reply")
    p.add_argument("--no-wait", action="store_true", help="deliver without waiting for the reply")
    p.set_defaults(fn=cmd_tell)

    p = sub.add_parser("brief", help="one screen: running, owner queue, threads, PRs, decisions, disk")
    p.add_argument("--no-prs", action="store_true", help="skip the GitHub PR lookups (faster)")
    p.add_argument("--full", action="store_true", help="do not truncate the decision lines")
    p.set_defaults(fn=cmd_brief)

    p = sub.add_parser("squad", help="ask up to 3 model seats once, then merge (one bounded round)",
                       description="One round: up to 3 one-shot seats in parallel, then a merge. "
                                   "Start with --dry-run to see the calls without making them.")
    p.add_argument("question")
    p.add_argument("--thread", help="council thread: append each reply, then the merge")
    p.add_argument("--tier", default="mix", choices=["mix", "free", "heavy"],
                   help="mix: squad.tsv; free: its free seats only; heavy: squad-heavy.tsv")
    p.add_argument("--roster", help="roster file to use instead of the tier's default")
    p.add_argument("--dry-run", action="store_true", help="show the calls, run nothing")
    p.set_defaults(fn=cmd_squad)

    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
