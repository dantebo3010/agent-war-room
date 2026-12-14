#!/usr/bin/env python3
"""brain - the war room's shared memory: search and remember, in plain files.

Markdown under HIVE_HOME (default: the repo folder) is the source of truth. This tool builds a
rebuildable SQLite full-text index over it and appends sourced entries to
memory. Nothing is stored only in the database; delete brain.db and reindex.

  brain index                      rebuild the index (memory, council, handoffs, feed, archive)
  brain search "react 19 types"     ranked hits: kind, path, matching snippet
  brain stats                      what is indexed
  brain remember --to decisions --text "..." --source "council 20261213-1315"
  brain forget                     delete the index (the files stay)
"""
import argparse
import datetime
import os
import sqlite3
import sys
from pathlib import Path

BUS = Path(os.environ.get('HIVE_HOME') or Path(__file__).resolve().parent.parent)
DB = Path(os.environ.get('BRAIN_DB') or BUS / '.brain' / 'brain.db')
MEMORY = BUS / 'memory'

SOURCES = [
    ('memory', MEMORY, '*.md'),
    ('council', BUS / 'council' / 'threads', '**/*.md'),
    ('handoff', BUS / 'inbox', '*/*.md'),
    ('archive', BUS / 'archive', '*.md'),
    ('vision', BUS, 'VISION.md'),
    ('vision', BUS, 'PLAN.md'),
]

STOP = set('a an and are as at be but by can could did do does for from had has have how i if in '
           'is it its like may might not of on or our should so than that the their them then there '
           'these they this to was we were what when where which who why will with would you your'.split())


def split_entries(text):
    """A memory file as one entry per bullet or heading block (continuation lines kept)."""
    out, cur = [], []
    for line in text.splitlines():
        if line.startswith('- ') or line.startswith('# '):
            if cur:
                out.append('\n'.join(cur).strip())
            cur = [line]
        elif cur:
            cur.append(line)
    if cur:
        out.append('\n'.join(cur).strip())
    return [e for e in out if e]


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute('CREATE VIRTUAL TABLE IF NOT EXISTS entries '
                'USING fts5(kind UNINDEXED, path UNINDEXED, line UNINDEXED, text)')
    return con


def index():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute('DROP TABLE IF EXISTS entries')
    con.execute('CREATE VIRTUAL TABLE entries '
                'USING fts5(kind UNINDEXED, path UNINDEXED, line UNINDEXED, text)')
    rows = 0
    for kind, root, pattern in SOURCES:
        if not root.is_dir():
            continue
        for f in sorted(root.glob(pattern)):
            if not f.is_file():
                continue
            try:
                text = f.read_text(errors='ignore')
            except OSError:
                continue
            if kind == 'memory':
                # one entry per rule, so a short rule is not buried inside one long file
                for i, entry in enumerate(split_entries(text), 1):
                    con.execute('INSERT INTO entries VALUES (?,?,?,?)',
                                (kind, str(f.relative_to(BUS)), str(i), entry))
                    rows += 1
                continue
            con.execute('INSERT INTO entries VALUES (?,?,?,?)',
                        (kind, str(f.relative_to(BUS)), '', text))
            rows += 1
    feed = Path(os.environ.get('WARROOM_LOG') or BUS / 'warroom' / 'WARROOM.log')
    if feed.is_file():
        for i, line in enumerate(feed.read_text(errors='ignore').splitlines()[-2000:], 1):
            con.execute('INSERT INTO entries VALUES (?,?,?,?)',
                        ('feed', 'warroom/WARROOM.log', str(i), line))
            rows += 1
    con.commit()
    print(f'indexed {rows} entries into {DB}')


def match_queries(q):
    """All words first, then any word - a query like 'hive first' must not drown in every entry with 'first'."""
    words = ''.join(c if c.isalnum() else ' ' for c in q).split()
    kept = [w for w in words if w.lower() not in STOP] or words
    terms = [f'"{w}"*' for w in kept]
    out = [' AND '.join(terms)] if len(terms) > 1 else []
    out.append(' OR '.join(terms))
    return out


def search(q, limit=8):
    con = connect()
    try:
        rows = []
        for mq in match_queries(q):
            rows = con.execute(
                'SELECT kind, path, line, snippet(entries, 3, "[", "]", " ... ", 12) '
                'FROM entries WHERE entries MATCH ? ORDER BY (kind = \'memory\') DESC, rank LIMIT ?',
                (mq, limit)).fetchall()
            if rows:
                break
    except sqlite3.OperationalError as e:
        print(f'search error: {e} (run: brain index)')
        return
    for kind, path, line, snip in rows:
        loc = f'{path}:{line}' if line else path
        print(f'[{kind}] {loc}')
        print(f'    {snip}')


def remember(to, text, source):
    f = MEMORY / f'{to}.md'
    MEMORY.mkdir(parents=True, exist_ok=True)
    date = datetime.date.today().isoformat()
    entry = f'- {date}: {text.strip()} Source: {source.strip()}.\n'
    with f.open('a') as fh:
        if fh.tell() == 0:
            fh.write(f'# {to}\n\n')
        fh.write(entry)
    print(f'appended to {f.relative_to(BUS)}: {entry.strip()}')


def stats():
    con = connect()
    for kind, n in con.execute('SELECT kind, count(*) FROM entries GROUP BY kind ORDER BY kind'):
        print(f'{kind}: {n}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd')
    sub.add_parser('index')
    sub.add_parser('stats')
    sub.add_parser('forget')
    s = sub.add_parser('search')
    s.add_argument('query', nargs='+')
    s.add_argument('--limit', type=int, default=8)
    r = sub.add_parser('remember')
    r.add_argument('--to', required=True, choices=['owner', 'vision', 'decisions', 'open-questions'])
    r.add_argument('--text', required=True)
    r.add_argument('--source', required=True)
    args = ap.parse_args()
    if args.cmd == 'index':
        index()
    elif args.cmd == 'search':
        search(' '.join(args.query), args.limit)
    elif args.cmd == 'remember':
        remember(args.to, args.text, args.source)
    elif args.cmd == 'stats':
        stats()
    elif args.cmd == 'forget':
        DB.unlink(missing_ok=True)
        print(f'deleted {DB}')
    else:
        ap.print_help()
