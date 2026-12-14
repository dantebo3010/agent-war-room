#!/usr/bin/env python3
"""Append-only shared threads for war-room agents. See README.md."""
import argparse
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(os.environ.get("HIVE_HOME") or Path(__file__).resolve().parent.parent) / "council" / "threads"
POST = Path(__file__).resolve().parent.parent / "warroom" / "post.sh"
KINDS = ["position", "critique", "help", "steer", "decision", "note"]


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slug(text):
    return (re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "thread")


def find(name):
    if Path(name).is_dir() and (Path(name) / "THREAD.md").exists():
        return Path(name)
    if (BASE / name).is_dir():
        return BASE / name
    matches = sorted(p for p in BASE.glob(f"*{name}*") if p.is_dir())
    if not matches:
        sys.exit(f"no thread matching {name!r}")
    if len(matches) > 1:
        sys.exit("ambiguous: " + ", ".join(m.name for m in matches))
    return matches[0]


def entries(td):
    return sorted((td / "entries").glob("*.md"))


def status(td):
    for line in (td / "THREAD.md").read_text().splitlines():
        if line.startswith("- status:"):
            return line.split(":", 1)[1].strip()
    return "?"


def cmd_open(a):
    BASE.mkdir(parents=True, exist_ok=True)
    td = BASE / (time.strftime("%Y%m%d-%H%M") + "-" + slug(a.topic))
    (td / "entries").mkdir(parents=True)
    (td / "THREAD.md").write_text(
        f"# {a.topic}\n\n- opened: {now()}\n- by: {a.owner}\n- agents: {a.agents or 'any'}\n"
        "- status: open\n\nAppend-only entries in entries/. To steer or help, append a new"
        " entry and reference the entry id.\n")
    print(td)


def cmd_list(a):
    if not BASE.exists():
        print("no threads")
        return
    for td in sorted(BASE.glob("*")):
        if td.is_dir():
            print(f"{td.name:48s} {status(td):6s} {len(entries(td))} entries")


def cmd_post(a):
    td = find(a.thread)
    n = len(entries(td)) + 1
    if a.file:
        text = Path(a.file).read_text()
    elif a.text:
        text = a.text
    else:
        text = sys.stdin.read()
    if not text.strip():
        sys.exit("empty entry")
    refs = " ".join(a.refs) if a.refs else ""
    path = td / "entries" / f"{n:04d}-{a.sender.lower()}-{a.kind}.md"
    path.write_text(f"from: {a.sender}\nkind: {a.kind}\ntime: {now()}\nrefs: {refs}\n\n{text.rstrip()}\n")
    print(path)
    if a.announce and POST.exists():
        subprocess.run([str(POST), a.sender.upper(),
                        f"council {td.name}: {a.sender} posted {a.kind} {n:04d}"], check=False)


def cmd_show(a):
    td = find(a.thread)
    print((td / "THREAD.md").read_text())
    files = entries(td)
    if a.tail:
        files = files[-a.tail:]
    for f in files:
        print(f"--- {f.name} " + "-" * 40)
        print(f.read_text())


def cmd_close(a):
    td = find(a.thread)
    n = len(entries(td)) + 1
    (td / "entries" / f"{n:04d}-decision.md").write_text(
        f"from: {a.owner}\nkind: decision\ntime: {now()}\nrefs:\n\n{a.decision}\n")
    head = (td / "THREAD.md").read_text().replace("- status: open", "- status: closed")
    (td / "THREAD.md").write_text(head)
    print(f"closed {td.name}: {a.decision}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="council")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open")
    o.add_argument("--topic", required=True)
    o.add_argument("--agents", default="")
    o.add_argument("--owner", default=os.environ.get("HIVE_NAME", "OWNER"))
    l = sub.add_parser("list")
    p = sub.add_parser("post")
    p.add_argument("thread")
    p.add_argument("--from", dest="sender", required=True)
    p.add_argument("--kind", choices=KINDS, default="note")
    p.add_argument("--refs", nargs="*", default=[])
    p.add_argument("--text")
    p.add_argument("--file")
    p.add_argument("--announce", action="store_true")
    s = sub.add_parser("show")
    s.add_argument("thread")
    s.add_argument("--tail", type=int, default=0)
    c = sub.add_parser("close")
    c.add_argument("thread")
    c.add_argument("--decision", required=True)
    c.add_argument("--owner", default="OWNER")
    a = ap.parse_args(argv)
    {"open": cmd_open, "list": cmd_list, "post": cmd_post, "show": cmd_show, "close": cmd_close}[a.cmd](a)


if __name__ == "__main__":
    main()
