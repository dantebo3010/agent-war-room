# brain - the war room's shared memory tool

One searchable place over everything the war room writes down. Plain files are
the truth; the SQLite index (`brain.db`) is rebuildable at any time (default `.brain/brain.db`, gitignored) and can be
deleted without losing anything.

## Use

```sh
python3 brain/brain.py index              # rebuild after files change
python3 brain/brain.py search "release checklist"
python3 brain/brain.py stats
python3 brain/brain.py remember --to decisions \
  --text "Ship the small version first" \
  --source "council 20261201-1000"
```

## What it indexes

- `memory/*.md` (owner, vision, decisions, open questions - created on first `remember`)
- `council/threads/**` (every meeting entry)
- `inbox/*/*.md` (handoff notes)
- `archive/*.md`
- `VISION.md`, `PLAN.md` (if you keep them)
- the last 2,000 lines of `warroom/WARROOM.log`

## Rules

- Append-only: `remember` adds a dated entry with a source; it never rewrites.
- A claim about the owner carries a source (file, thread id, or his raw words).
- No personal names, no secrets, no tokens in entries.
- The index is disposable: `brain forget` deletes it; `brain index` rebuilds it.

## OpenCode wiring (optional MCP)

The CLI works from any agent with a shell, on any platform. To expose it as an
MCP tool in OpenCode instead, wrap it in a stdio MCP server and register that in
`opencode.json` - not done yet, on purpose: the CLI is the portable version.
