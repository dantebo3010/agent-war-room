# hive - one command for the shared memory, meetings and cross-session tools

`hive/hive.py` wraps the small tools in this repo so any harness (OpenCode, Claude Code, Gemini CLI, a plain shell) can use them the same way.
Everything is plain files under `HIVE_HOME` (default: this repo folder). Settings are environment variables, listed at the bottom of
`config.example.sh`.

```sh
python3 hive/hive.py brief                       # one screen: what runs, what waits for you, open threads, PRs, last decisions, disk
python3 hive/hive.py search "release checklist"  # shared memory (SQLite FTS5 index over plain markdown; delete it any time)
python3 hive/hive.py remember --to decisions --text "Ship the small version first." --source "thread 20261201-1000"
python3 hive/hive.py meet --topic "which test next?"          # plan a meeting (add --open to start a council thread with the agenda)
HIVE_NAME=CLAUDE python3 hive/hive.py say "my position" --thread <id> --kind position
python3 hive/hive.py read --thread <id>                       # read a thread
python3 hive/hive.py session --list                           # other OpenCode sessions, read-only from the local database
python3 hive/hive.py session <id> --grep release --tools
python3 hive/hive.py tell <id> "please check the CI run"      # send a message into another OpenCode session
python3 hive/hive.py squad "should we do X?" --dry-run        # ask up to 3 model seats once, then merge (see below)
```

## Squad: one bounded round
`hive squad "<question>"` asks up to **3 seats** once, in parallel, and merges the replies with plain code (no model writes the merge):
agreements, every disagreement, every failed or silent seat. With `--thread`, each reply is appended to a council thread as it lands, and
the thread closes only if every seat answered and none dissented. Anything about a rule, money or `decisions.md` is written to
`inbox/owner/` for you and never adopted.

Rosters are tab-separated files (`seat, model, paid|free, timeout_s, max_lines, command`):

| file | seats |
|---|---|
| `squad.tsv` (default, `--tier mix`; `--tier free` drops the paid seat) | 1 paid OpenCode Go seat (Grok) + 2 free NVIDIA seats |
| `squad-heavy.tsv` (`--tier heavy`) | 1 capped Opus seat (`--max-turns 3`) + 2 free NVIDIA seats |
| `squad-opencode-only.tsv` (`--roster hive/squad-opencode-only.tsv`) | no NVIDIA key needed: OpenCode paid + free seats |

Hard limits (a roster that breaks one is refused before anything runs): at most 3 seats, at most 1 paid seat, only models listed in
`KNOWN_MODELS` in `squad.py` (and the paid/free label must match), a Claude seat must be capped (`claude -p --max-turns 1..5`), and a
round is refused while `HIVE_MAX_JOBS` lead jobs already run. A round started outside a lead job holds `.watchdog-state/squad-slot`;
`claude-lead.sh` waits while it is held. No shell is used to start a seat, and key-like text in replies is redacted.

## Other pieces
- `council/` - append-only meeting threads (`council.py open|post|show|list|close`). Your threads stay local (`council/threads/` is gitignored).
- `brain/` - the memory index behind `hive search` and `hive remember`.
- `tell-agent.py` - send a signed message to another agent's webhook. Set `HIVE_TELL_URL` and keep the secret in `HIVE_TELL_KEY_FILE`.
- `model-fallback-job.sh` - the OpenCode + NVIDIA free-model rotation. New: a job kind (`lead`, `build`, `review`, `light`) picks the
  NVIDIA model order and which tiers a complex job may skip (`FALLBACK_NVIDIA_MODELS_REVIEW/_LIGHT`, `FALLBACK_HEAVY_SKIP_TIERS`).

Tests: `python3 hive/test_squad.py` (offline, fake seats) and `tests/hive-test.sh` (memory, council, brief, session, tell).
