# Agent War Room

A small, copy-and-paste toolkit for running **several AI agents as one team** on a Mac, without
burning through your Claude usage limits.

It is built around one person's real setup: **Claude** (Opus plans, Sonnet builds) plus
**Antigravity** (`agy`) as the orchestrator, all talking in one shared chat log called the *war room*.
Everything is plain shell scripts and text files, so you can read all of it in ten minutes.

## Who is this for?

You pay for Claude (and maybe Antigravity), you keep hitting the usage cap, and you want your agents
to work like a team instead of one expensive chat that runs all day.

## What it does

- **War-room chat log**: one plain text file. Agents post with `warroom/post.sh`; you type in
  `warroom/chat.sh` (or the single-window `warroom/warroom-console.py`) and appear as `BOSS`.
  `warroom/warroom-view.sh` is a colour live view.
- **Planner vs builder split**: Opus only *plans* (read-only, 20-turn cap, `opus-plan.sh`). Sonnet
  *builds* (fresh session, own git worktree when T3 is up, 60-turn cap, one small job per run, `claude-job.sh`).
- **Orchestrator**: Antigravity runs the loop, reads the plan, gives orders and reviews.
- **Watchdog** (`watchdog.sh`): a free shell loop instead of a paid babysitter. It restarts an
  orchestrator that is alive but silent for 30+ minutes, notes frozen builder jobs, keeps the Mac awake
  while agents work, and respects a daily relaunch cap and quota pauses.
- **Quick replies to you**: if your message sits unanswered for about 2 minutes, the watchdog starts
  one short run of a *cheap* model that answers in one line and notes any task in the plan.
- **Quiet night shutdown** (`quiet-shutdown.sh`): at night, when every agent has been quiet for
  30 minutes, post a note and shut the Mac down.
- **One "today's plan" file** (`TODAY-PLAN.md`): the single instruction file every relaunched agent
  reads, so nothing restarts with a stale prompt. Edit this file, not old prompts.
- **Job queues** (`night-queue.sh`, `team-helpers.sh`): run the planner's jobs one at a time, send Mac
  notifications, write an evening digest with the cheap model.
- **Optional learner** (`learner/`): grows a rulebook from lessons agents tag in the war room.

## What's new (Dec 2026)

Plain English, newest ideas first:

0. **The hive (new).** `hive/hive.py` is one command for shared memory (`search`, `remember`), meetings (`meet`, `say`, `read`, council
   threads), a squad round that asks up to 3 model seats once and merges the answers with plain code, `brief` (one screen of what
   needs you), read-only views into other OpenCode sessions (`session`, `watch`), and `tell`, which sends a message into one. `model-fallback-job.sh` learned job kinds
   (lead, build, review, light) so a review job can start on a different model than the builder and a complex job can skip flash-only
   tiers. `tell-agent.py` posts a signed message to another agent's webhook. See `hive/README.md`.
1. **The watchdog now unsticks things by itself.** If a test or build that a builder job started has been running for more than 15
   minutes, the watchdog stops that one process (the job carries on and sees a failed command). For a planned long run, add a line to a
   file called `LONG_RUN_OK`, for example `lead/20261209-1146 70` (70 minutes; lines with a date and time expire after 3 hours). A *lead*
   job that has shown no file changes for 45+ minutes and has nothing running under it is ended so a fresh one can start. Switch that
   off by creating a file called `FROZEN_KILL_OFF`. Settings: `STUCK_TEST_SECS`, `STUCK_TEST_REGEX`, `CLAUDE_STALE`, `LEAD_PREFIX`.
2. **You get a real answer when you write in the war room.** A line from you is only counted as answered by a real reply (not by an
   agent that happens to mention you). After about 2 minutes `quick-reply.sh` answers your actual question first, in plain words, then
   adds a short status line. If you gave an instruction ("make this top priority") it is queued for the next lead job; if it needs a
   decision only a human can make, it says "This needs a decision: ...". It never posts the same reply twice in a row, and if the model
   is down it says so honestly. At the same time, if no lead job is running, one is started right away (the daily cap, the night
   block, the disk check and the pause flags still apply).
3. **The lead loop has settings.** `claude-lead.sh` starts at most `LEAD_MAX_DAY` jobs a day (default 100), waits `LEAD_MIN_GAP`
   seconds between starts (default 60), and pauses for `LEAD_PAUSE_SECS` (default 1 hour) after the builder says it hit a usage
   limit. Pause by hand: create a file called `LEAD_OFF`. The fallback runner has a lane cap too: `FALLBACK_MAX_LIVE` jobs at
   once (default 2) and `FALLBACK_MIN_GAP` seconds between starts (default 60), counted under a lock before a worktree is made,
   so a loop that calls it every minute cannot fan out duplicate jobs.
4. **A web page for your phone** (`webui/`): read what the agents are doing, see questions waiting for you, answer from your phone.
   It sits behind a password from a local file you create and a free Cloudflare tunnel that restarts itself when it dies. See
   `webui/README.md`. Nothing secret is in this repo: the password, the bookmark secret and the Gemini key are local files you make.
5. **Quick-reply model.** The default is a cheap Gemini call (`gemini-ask.sh`, key in a local file). Point `ASK_CMD` at any script that
   reads a prompt on stdin and prints an answer to use another model.

Run all the tests with one command: `tests/run-all.sh`. That runs every suite in order -- the `tests/*-test.sh` scripts, `warroom/test-sprites.py`, `hive/test_squad.py`, `learner/test_observe.py`, `tests/test_warroom_console.py`, the `webui` unit tests and `webui/test_tunnel.sh` -- prints one PASS/FAIL line per suite, and exits non-zero if any suite failed. CI runs the same script on macOS for every push and pull request, plus a secret scan that fails if `config.sh` is tracked or a tracked file looks like it contains a real key.

## The cost-saving rules

1. **Capped, fresh Sonnet runs.** Every builder run is a new session with a hard turn cap. Long
   conversations re-read their whole history on every step, so they get expensive.
2. **One small job per run.** Finish, leave a handoff note, stop.
3. **Opus plans only.** It reads and writes job prompts; it never edits code.
4. **Cheap model for mundane work.** Reading logs, triage, quick replies and digests go to the cheap
   model, so Claude never reads bulk output.
5. **Never open uncapped interactive CLIs** for agent work. Use `claude -p --max-turns N`.
6. **Watchdog instead of a paid babysitter.** A shell loop costs nothing.
7. **Quiet shutdown at night.** No idle agents, no wasted usage, no surprise relaunch loops.

## Requirements

- macOS (the scripts use `stat -f`, `caffeinate`, `osascript`, `launchd`)
- Claude Code CLI (`claude`), signed in
- Optional: T3 Code headless server (builder jobs get their own thread and worktree; without it,
  `claude-job.sh` falls back to `claude -p`)
- Optional: Antigravity CLI (`agy`) for the orchestrator and cheap-model workers
- Optional: `gh` (GitHub CLI) for merged-PR notifications

## Quickstart

```sh
git clone <this repo> agent-war-room && cd agent-war-room
cp config.example.sh config.sh        # then edit config.sh: repo path, model names, hours...
cp examples/TODAY-PLAN.example.md TODAY-PLAN.md   # edit it for your project
./wake.sh                             # starts the watchdog and prints a plain status
./warroom/warroom-console.py          # open the war room and talk (needs a real terminal)
```

Useful commands:

```sh
./opus-plan.sh my-goal.md                       # planner writes builder jobs
./claude-job.sh feat/thing prompts/job-1.md     # one builder job
./night-queue.sh &                              # run prompts/job-1..4.md one at a time
./quiet-shutdown.sh &                           # arm the night shutdown
./install-launchagent.sh                        # start the watchdog at every login
```

Test the shutdown safely first:
`QUIET_DRY_RUN=1 QUIET_IGNORE_NIGHT=1 QUIET_SKIP_INITIAL_SLEEP=1 ./quiet-shutdown.sh once`

## Pick a team

Four starter teams, from $0 to your existing Claude plan. A team sets the planner
and builder, and which fallback tiers run when Claude is resting. Switching never
touches your keys or your `config.sh`; a running job finishes on the old team.

| Team | Cost | Planner | Builder / fallback order |
|---|---|---|---|
| `zero-dollar` | $0 | cheap model | free tiers only: OpenCode free, NVIDIA free, OpenRouter free, Cloudflare, Gemini Flash-Lite |
| `budget` | about $10-20/month | cheap model | Sonnet, then free tiers, OpenCode Go, OpenRouter paid, extra Gemini, Kimi |
| `heavyweight` | your Claude plan | Opus (read-only) | Sonnet; while resting, NVIDIA Kimi K3.1 Pro and Mistral Large 4 first |
| `student-teacher` | $0 with GitHub Education | Copilot or cheap | GitHub Copilot CLI, then free tiers only |

```sh
./setup.sh                       # menu: pick a team, add keys, preview, apply
./setup.sh --preset zero-dollar  # apply one team in one command
./setup.sh --list                # list teams
./setup.sh --status              # active team, tiers in order, keys set/missing
./setup.sh --dry-run --preset budget   # show what would change, write nothing
./setup.sh --undo                # go back to the previous team
./setup.sh --custom              # copy the active team's values into config.sh to edit by hand
```

Keys are one file each in `~/.awr/`, mode 600: `gemini-key`, `openrouter-key`,
`nvidia-key`, `opencode-key`, `cloudflare-key`, `cloudflare-account-id`. Type them
at the hidden prompt or in the Team card on the phone page. They are never printed.
Tiers whose key is missing are skipped. The strongest planners (Claude Opus,
Gemini 4) are still better on the hardest planning and bugs; the free teams are
for everyday volume at $0.

## File map

```
config.example.sh      all settings (copy to config.sh)
lib.sh                 loads defaults, then the active team preset, then your config.sh
setup.sh               pick/switch teams, key prompts, status, dry-run, undo, smoke test
model-fallback-job.sh  capped builder job that walks the ordered fallback tiers
presets/               the four starter teams and a plain-English guide
claude-job.sh          builder: fresh Sonnet job (T3 or `claude -p` fallback)
opus-plan.sh           planner: read-only Opus, 20 turns
watchdog.sh            restart frozen agents, unstick runaway tests / frozen lead jobs, answer you
claude-lead.sh         starts ONE capped lead job per minute-check (daily cap, gap, night, disk, pause flags)
quick-reply.sh         direct answer to an owner line (default model call: gemini-ask.sh)
gemini-ask.sh          cheap Gemini call, key from a local file
webui/                 phone page (server.py, index.html, login.html, start.sh, tunnel.sh, tests, README)
tests/                 quick-reply-test.sh, unstick-test.sh, setup-test.sh, fallback-test.sh, hive-test.sh
agent-activity.sh      working-vs-frozen detection (sourced by the others)
wake.sh                start watchdog + plain status
quiet-shutdown.sh      night shutdown when all quiet
night-queue.sh         planner's jobs, one at a time
team-helpers.sh        day queue, notifications, evening digest
install-launchagent.sh start at login (fills launchd/*.template with your $HOME)
warroom/               post.sh, chat.sh, warroom-view.sh, warroom-console.py
hive/                  hive.py (search, remember, brief, meet, say, read, session, watch, tell, squad), squad.py, meet.py, rosters, README
council/               council.py: append-only meeting threads
brain/                 brain.py: rebuildable memory index
tell-agent.py          signed message to another agent's webhook (URL and secret from your environment)
learner/               observe.py (rulebook from LESSON: lines), run_learner.sh
examples/              TODAY-PLAN.example.md
prompts/               your job prompts (planner output)
```

```
        you (BOSS) ---> war-room log <--- orchestrator (agy)
                            ^   ^              |
          watchdog ---------+   +-- builder (Sonnet jobs) <-- planner (Opus)
   (restart, quick reply, shutdown)
```

## The learner (optional)

`learner/observe.py` scans the war room for lines like `LESSON: [signals] reset the handler first`,
de-duplicates them and writes `learner/data/PLAYBOOK.md`, grouped by topic with the most frequent first.
Agents read the playbook before similar work. The original setup also had an adaptive fuzzer that
spent more test runs on the topics that had caught the most bugs and saved the traces for training;
that part was tied to one project, so it is only described here: keep a weight per topic, bump it
when a probe finds a bug, pick the next probe by weight, and post every catch to the war room.

## Safety / privacy

Local files you create and never commit (all gitignored): `config.sh`, `~/.awr/webui-password`, `~/.awr/bookmark-secret`,
`~/.awr/gemini-key`, `~/.awr/openrouter-key`, `~/.awr/nvidia-key`, `~/.awr/opencode-key`, `~/.awr/cloudflare-key`,
`~/.awr/cloudflare-account-id`, `~/.awr/active-preset`, `~/.awr/previous-preset`, `LEAD_OFF`, `LONG_RUN_OK`, `FROZEN_KILL_OFF`.


- **Never commit keys.** `config.sh`, `*.key`, `.*-key`, `*token*`, `.relay-tokens`, `.env`, logs,
  state folders, your `TODAY-PLAN.md`, inbox and learner data are all in `.gitignore`.
- Keep API keys outside the repo (for example in your keychain).
- The scripts start agents with `--dangerously-skip-permissions` so they can run unattended. Only point
  them at a repo you can afford to have changed, use a separate worktree, and protect your main branch.
- The night shutdown really powers the Mac off. Dry-run it first.
- Review everything before you publish your own war-room log: it can contain project details.

## License

MIT, see `LICENSE`.
