#!/usr/bin/env python3
"""A meeting protocol on top of council threads.

  meet.py plan --topic "..."
  meet.py open --topic "..."
  meet.py status <thread>
  meet.py close <thread> --decision "..."

The orchestrator is a rules stub standing in for the model step: it reads the
brain and the playbook, decides a format and rounds, and writes the agenda.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

import os
ROOT = Path(__file__).resolve().parent.parent
BUS = Path(os.environ.get('HIVE_HOME') or ROOT)
HERE = Path(__file__).resolve().parent
COUNCIL = ROOT / 'council' / 'council.py'
MEMORY = BUS / 'memory'

DECIDE = ('should', 'which', 'how', 'why', 'better', 'versus', ' vs ', 'or ')
EXPLAIN = ('what is', 'what are', 'where', 'who is', 'list ')


def brain_search(q, limit=6):
    out = subprocess.run([sys.executable, str(ROOT / 'brain' / 'brain.py'), 'search', q],
                         capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if l.startswith('[')][:limit]


def owner_context(topic):
    words = [w.lower() for w in re.findall(r'[a-z]{4,}', topic.lower())]
    lines = []
    for f in (MEMORY / 'owner.md', MEMORY / 'raw-owner-words.md'):
        if not f.is_file():
            continue
        for line in f.read_text(errors='ignore').splitlines():
            low = line.lower()
            if any(w in low for w in words):
                lines.append(f'{f.name}: {line.strip()[:160]}')
    return lines[:6]


def playbook():
    p = HERE / 'playbook.md'
    if not p.is_file():
        return []
    return [l.strip() for l in p.read_text().splitlines() if l.strip().startswith('- ')]


def stacks():
    p = HERE / 'stacks.md'
    names = []
    if p.is_file():
        for line in p.read_text().splitlines():
            m = re.match(r'^- ([A-Z][A-Z0-9.\-]+):', line)
            if m and 'resting' not in line.lower():
                names.append(m.group(1))
    return names or ['GEMINI', 'KIMI']


ASK = ROOT / 'gemini-ask.sh'


MAX_TURNS = 3   # every Claude call here is capped, the same limit squad.py enforces (1 to 5)


def _run(cmd, prompt, timeout):
    try:
        out = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 and out.stdout.strip() else None


def ask_model(prompt):
    """One-shot thinking call: Opus for judgement, then the cheap Gemini key, then Claude."""
    answer = _run(['claude', '-p', '--model', 'opus', '--max-turns', str(MAX_TURNS)], prompt, 180)
    if answer:
        return answer, 'opus'
    if ASK.is_file():
        answer = _run(['zsh', str(ASK)], prompt, 120)
        if answer:
            return answer, 'gemini-3.5-flash-lite'
    answer = _run(['claude', '-p', '--max-turns', str(MAX_TURNS)], prompt, 180)
    if answer:
        return answer, 'claude'
    return None, None


def think(topic, base):
    """The orchestrator step: a thinking model plans the meeting from the brain's context."""
    prompt = f"""You orchestrate a small multi-agent war room. Plan a meeting for the question below.

Question: {topic}

Owner context (the owner's words, from memory):
{chr(10).join(base['owner']) or '(none)'}

Lessons from the playbook:
{chr(10).join(base['lessons'][:8]) or '(none)'}

Stacks available: {', '.join(stacks())}

Choose the cheapest format that does the question justice:
- answer: no meeting, one stack answers directly
- consult: one round, 1-2 stacks
- debate: two rounds (positions, then critiques), 2-3 stacks

Reply with exactly three lines, nothing else:
format: <answer|consult|debate>
stacks: <comma-separated names from the available list>
why: <one plain sentence>
"""
    answer, who = ask_model(prompt)
    if not answer:
        return None
    fields = {}
    for line in answer.splitlines():
        for k in ('format', 'stacks', 'why'):
            if line.lower().startswith(k + ':'):
                fields[k] = line.split(':', 1)[1].strip()
    fmt = fields.get('format', '').lower()
    if fmt not in ('answer', 'consult', 'debate'):
        return None
    names = [n.strip().upper() for n in fields.get('stacks', '').split(',') if n.strip()]
    return {
        'format': fmt,
        'rounds': {'answer': 0, 'consult': 1, 'debate': 2}[fmt],
        'participants': names[:3] or base['participants'],
        'why': fields.get('why', ''),
        'by': f'model ({who})',
    }


def plan(topic):
    t = topic.lower()
    fmt, rounds = 'debate', 2
    if any(k in t for k in EXPLAIN):
        fmt, rounds = 'consult', 1
    elif not any(k in t for k in DECIDE):
        fmt, rounds = 'answer', 0
    base = {
        'format': fmt,
        'rounds': rounds,
        'participants': stacks()[:3],
        'hits': brain_search(topic),
        'owner': owner_context(topic),
        'lessons': playbook(),
        'why': 'rules stub',
        'by': 'stub',
    }
    thought = think(topic, base)
    if thought:
        base.update(thought)
    return base


def show(p):
    print(f"orchestrator: {p['by']} - {p['why']}")
    print(f"format: {p['format']}  rounds: {p['rounds']}  stacks: {', '.join(p['participants'])}")
    print('owner context:')
    for l in p['owner']:
        print('  -', l)
    print('brain hits:')
    for h in p['hits']:
        print('  ', h)
    print(f"playbook lessons: {len(p['lessons'])}")
    for l in p['lessons'][:4]:
        print('  ', l)


def agenda(topic, p):
    lines = [
        'Meeting agenda (orchestrator stub)',
        f'- Question: {topic}',
        f"- Format: {p['format']}, {p['rounds']} round(s), stacks: {', '.join(p['participants'])}",
    ]
    if p['rounds'] >= 1:
        lines.append('- Round 1: each stack posts one `position` - its answer plus the strongest '
                     'fact or number it can cite.')
    if p['rounds'] >= 2:
        lines.append('- Round 2: each stack posts one `critique` refing at least one Round-1 entry. '
                     'Disagree with a new entry; never edit another stack\'s.')
    lines += [
        '- Close: the orchestrator records a `decision`, or escalates to the owner when the '
        'positions still disagree.',
        '',
        'Owner context (words from the owner, from memory, not guesses):',
    ]
    lines += [f'  - {l}' for l in p['owner']] or ['  - (nothing matched; check memory/)']
    lines += ['', 'Lessons read from the playbook:']
    lines += [f'  {l}' for l in p['lessons'][:6]] or ['  - (empty)']
    lines += ['', 'Brain hits the orchestrator started from:']
    lines += [f'  {h}' for h in p['hits']] or ['  - (none)']
    return '\n'.join(lines)


def open_thread(topic):
    p = plan(topic)
    out = subprocess.run(
        [sys.executable, str(COUNCIL), 'open', '--topic', topic,
         '--agents', ','.join(a.lower() for a in p['participants'])],
        capture_output=True, text=True, check=True).stdout.strip()
    name = Path(out.splitlines()[-1]).name
    subprocess.run(
        [sys.executable, str(COUNCIL), 'post', name, '--from', 'HIVE',
         '--kind', 'note', '--text', agenda(topic, p)],
        check=True, capture_output=True, text=True)
    print(f'opened {name}')
    show(p)
    return name


def status(name):
    d = BUS / 'council' / 'threads' / name
    entries = sorted((d / 'entries').glob('*.md'))
    print(f'{name}: {len(entries)} entries')
    for e in entries:
        lines = e.read_text(errors='ignore').splitlines()
        frm = next((l[6:] for l in lines if l.startswith('from: ')), '?')
        kind = next((l[6:] for l in lines if l.startswith('kind: ')), '?')
        refs = next((l[6:] for l in lines if l.startswith('refs: ')), '')
        print(f'  {e.name}: {frm} {kind}{" refs " + refs if refs else ""}')


def close(name, decision):
    subprocess.run([sys.executable, str(COUNCIL), 'close', name, '--decision', decision], check=True)
    print(f'closed {name}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd')
    for cmd in ('plan', 'open'):
        s = sub.add_parser(cmd)
        s.add_argument('--topic', required=True)
    s = sub.add_parser('status')
    s.add_argument('thread')
    s = sub.add_parser('close')
    s.add_argument('thread')
    s.add_argument('--decision', required=True)
    args = ap.parse_args()
    if args.cmd == 'plan':
        show(plan(args.topic))
    elif args.cmd == 'open':
        open_thread(args.topic)
    elif args.cmd == 'status':
        status(args.thread)
    elif args.cmd == 'close':
        close(args.thread, args.decision)
    else:
        ap.print_help()
