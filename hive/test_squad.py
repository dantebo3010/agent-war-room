#!/usr/bin/env python3
"""Offline tests for `hive squad`: fake rosters of echo/sh commands, a throwaway HOME, a fake ps.
No model is called.  Run: python3 hive/test_squad.py"""
import fcntl
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REAL = Path(__file__).resolve().parent.parent
HIVE = REAL / "hive" / "hive.py"
FREE = ["nvidia/moonshotai/kimi-k3.1-pro", "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
        "nvidia/z-ai/glm-5.3-flash", "opencode/deepseek-v4.1-flash-free"]
PAID = "opencode-go/grok-4.7"
AGREE = r"printf 'VERDICT: agree\nOWNER: no\nAGREE: small is fine\n'"
DISSENT = r"printf 'VERDICT: dissent\nOWNER: no\nDISAGREE: too big\n'"


class Squad(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="squad-test-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.bus = self.home / "hive-home"          # HIVE_HOME: where the data lives
        for d in ("council/threads", "warroom", "inbox", "memory", "bin"):
            (self.bus / d).mkdir(parents=True)
        (self.bus / "memory" / "decisions.md").write_text("keep\n")
        self.jobs()
        self.env = dict(os.environ, HOME=str(self.home), HIVE_HOME=str(self.bus), AWR_HOME=str(self.bus),
                        PATH=f"{self.bus / 'bin'}:{os.environ['PATH']}")
        self.env.pop("STATE_DIR", None)
        self.env["WARROOM_LOG"] = str(self.bus / "warroom" / "WARROOM.log")
        self.env.pop("HIVE_JOB_REGEX", None)
        self.env.pop("HIVE_MAX_JOBS", None)
        self.thread = Path(self.run_py(str(REAL / "council" / "council.py"), "open",
                                       "--topic", "t").stdout.strip())

    def jobs(self, *names):
        ps = self.bus / "bin" / "ps"
        ps.write_text("#!/bin/sh\n" + "".join(f"echo 'x /w/worktrees/my-project/{n}-abc'\n" for n in names))
        ps.chmod(0o755)

    def run_py(self, *args, cwd=None):
        return subprocess.run([sys.executable] + list(args), env=self.env, cwd=str(cwd or self.home),
                              capture_output=True, text=True, timeout=60)

    def roster(self, *rows):
        """rows: (command, model=a free one, cost=free, timeout=20, lines=20)"""
        out = []
        for i, row in enumerate(rows):
            row = (row,) if isinstance(row, str) else row
            cmd, model, cost, timeout, lines = list(row) + [FREE[i % 4], "free", "20", "20"][len(row) - 1:]
            out.append("\t".join([f"s{i + 1}", model, cost, timeout, lines, cmd]))
        path = self.home / "roster.tsv"
        path.write_text("# fake\n" + "\n".join(out) + "\n")
        return path

    def squad(self, rows, *extra, q="which test next?", thread=True, cwd=None):
        args = [str(HIVE), "squad", q, "--roster", str(self.roster(*rows))]
        if thread:
            args += ["--thread", str(self.thread)]
        return self.run_py(*args, *extra, cwd=cwd)

    def entries(self):
        return {p.name: p.read_text() for p in sorted((self.thread / "entries").glob("*.md"))}

    def state(self):
        return (self.thread / "THREAD.md").read_text().split("- status: ")[1].split()[0]

    def refused(self, rows, words):
        r = self.squad(rows)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("refused", r.stderr)
        self.assertIn(words, r.stderr)
        self.assertEqual(self.entries(), {})

    # --- roster rules ---
    def test_roster_limits(self):
        ran = self.home / "ran"
        cmd = f"touch {ran}"
        self.refused([cmd] * 4, "at most 3")
        self.refused([(cmd, PAID, "paid"), (cmd, "opencode-go/glm-5.3", "paid")], "at most 1")
        self.refused([(cmd, "made-up/model")], "unknown model")
        self.refused([(cmd, PAID, "free")], "is a paid model")
        self.refused([(cmd, FREE[0], "free", "0")], "timeout_s")
        self.assertFalse(ran.exists())

    def test_uncapped_claude_seat_is_a_hard_error(self):
        ran = self.home / "ran"
        for cmd, model in [
            ("claude -p --model opus", "opus"),
            ("claude --model opus --max-turns 3", "opus"),
            ("claude -p --model opus --max-turns 99", "opus"),
            ("claude -p --max-turns 3 --max-turns=50", "opus"),
            ("claude -p -- --max-turns 3", "opus"),
            ("claude -p hello", FREE[0]),
            (f"touch {ran}", "opus"),
            ("sh -c 'claude -p --max-turns 3'", FREE[0]),
            ("env claude -p --max-turns 3", "sonnet"),
            ("opencode run -m openrouter/anthropic/claude-opus {prompt}", FREE[0]),
        ]:
            with self.subTest(cmd=cmd):
                # a good seat beside it must not run either
                self.refused([f"touch {ran}", (cmd, model, "free" if model in FREE else "paid")],
                             "Claude seat 's2' is not capped")
        self.assertFalse(ran.exists())

    def test_capped_claude_forms_pass_and_dry_run_calls_nothing(self):
        for cmd in ("claude -p --model {model} --max-turns 3", "claude --print --max-turns=2",
                    "~/war-room/opus-plan.sh {promptfile}"):
            r = self.squad([(cmd, "opus", "paid")], "--dry-run")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("nothing is called", r.stdout)
        self.assertEqual(self.entries(), {})

    def test_shipped_rosters_load(self):
        sys.path.insert(0, str(REAL / "hive"))
        import squad
        for name in set(squad.ROSTERS.values()):
            seats = squad.load_roster(REAL / "hive" / name)
            self.assertEqual(len(seats), 3, name)
            self.assertEqual(sum(s["cost"] == "paid" for s in seats), 1, name)

    def test_tier_free_skips_the_paid_seat(self):
        ran = self.home / "ran"
        r = self.squad([(f"touch {ran}", PAID, "paid"), AGREE], "--tier", "free")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(ran.exists())
        self.assertIn("Not asked (--tier free): s1", r.stdout)

    # --- the round ---
    def test_all_agree_closes_the_thread(self):
        r = self.squad([AGREE, AGREE])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state(), "closed")
        names = " ".join(self.entries())
        self.assertIn("squad-s1-position", names)
        self.assertIn("squad-s2-position", names)
        last = list(self.entries().values())[-1]
        self.assertIn("from: hive-squad", last)
        self.assertIn("- s1: small is fine", last)
        self.assertIn("AUTO-CLOSED", last)

    def test_dissent_stays_open_and_is_listed(self):
        sneaky = r"printf 'VERDICT: agree\nOWNER: no\n- **DISAGREE:** one catch\n'"
        r = self.squad([AGREE, DISSENT, sneaky])
        self.assertEqual(self.state(), "open", r.stderr)
        self.assertIn("- s2: too big", r.stdout)
        self.assertIn("- s3: one catch", r.stdout)
        self.assertIn("LEFT OPEN: a seat dissented", r.stdout)

    def test_no_verdict_line_is_not_agreement(self):
        r = self.squad([AGREE, "echo sounds good to me"])
        self.assertEqual(self.state(), "open", r.stderr)
        self.assertIn("no clear answer", r.stdout)

    def test_failed_and_silent_seats_are_listed_and_killed(self):
        late = self.home / "late"
        r = self.squad([AGREE, "sh -c 'echo boom >&2; exit 3'",
                        (f"sh -c 'sleep 3; touch {late}'", FREE[2], "free", "1")])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- s2: failed, exit 3: boom", r.stdout)
        self.assertIn("- s3: silent, no reply within 1s (killed)", r.stdout)
        self.assertEqual(self.state(), "open")
        time.sleep(3)
        self.assertFalse(late.exists(), "a timed-out seat kept running")

    def test_empty_reply_and_missing_command_exit_1(self):
        r = self.squad(["true", "no-such-command-here"])
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("s1: silent, empty reply", r.stdout)
        self.assertIn("s2: failed, could not start", r.stdout)

    def test_parallel_and_each_reply_lands_before_the_round_ends(self):
        seen = self.home / "seen"
        start = time.time()
        r = self.squad([AGREE, f"sh -c 'sleep 2; ls {self.thread}/entries > {seen}; sleep 1'",
                        "sleep 3"])
        self.assertLess(time.time() - start, 5.5, r.stderr)
        self.assertIn("squad-s1-position", seen.read_text())

    def test_line_cap_keeps_dissent_from_below_the_cap(self):
        cmd = r"printf 'VERDICT: agree\nOWNER: no\nfiller\nfiller\nDISAGREE: buried\n'"
        r = self.squad([(cmd, FREE[0], "free", "20", "3")])
        reply = [t for n, t in self.entries().items() if "squad-s" in n][0]
        self.assertIn("[cut: 2 more lines over the 3-line cap]", reply)
        self.assertNotIn("buried", reply)
        self.assertIn("- s1: buried", r.stdout)
        self.assertEqual(self.state(), "open")

    def test_prompt_arrives_as_argument_stdin_or_file_without_a_shell(self):
        q = "a $(touch pwned) question"
        for cmd in ("echo {prompt}", "cat", "cat {promptfile}"):
            r = self.squad([cmd], q=q, thread=False)
            self.assertIn(f"Question: {q}", r.stdout, cmd)
            # a seat that only repeats the prompt has not agreed to anything
            self.assertIn("a seat gave no clear answer", r.stdout, cmd)
        self.assertEqual(list(self.home.rglob("pwned")), [])

    # --- owner gate ---
    def test_owner_gate(self):
        flagged = r"printf 'VERDICT: agree\nOWNER: yes\n'"
        noted = r"printf 'VERDICT: agree\nOWNER: no\nAGREE: add it to decisions.md\n'"
        for n, (rows, q) in enumerate([([AGREE], "should we spend $10 on this?"),
                                       ([AGREE], "change the merge rule?"),
                                       ([flagged], "which test next?"),
                                       ([noted], "which note next?")], 1):
            r = self.squad(rows, q=q)
            self.assertIn("SENT TO OWNER, nothing adopted", r.stdout, q)
            self.assertEqual(self.state(), "open", q)
            self.assertEqual(len(list((self.bus / "inbox" / "owner").glob("*squad*.md"))), n, r.stderr)
        self.assertIn("HIVE-SQUAD: OWNER,", (self.bus / "warroom" / "WARROOM.log").read_text())
        self.assertEqual((self.bus / "memory" / "decisions.md").read_text(), "keep\n")
        self.assertFalse((self.bus / ".watchdog-state" / "owner-queue").exists())

    # --- the 2-job cap ---
    def test_refused_when_two_jobs_run_but_fine_inside_one(self):
        self.jobs("lead-1", "lead-2")
        self.refused([AGREE], "2 jobs already running")
        inside = self.home / "worktrees" / "my-project" / "lead-1-abc"
        inside.mkdir(parents=True)
        self.assertEqual(self.squad([AGREE], cwd=inside).returncode, 0)

    def test_outside_round_holds_a_job_slot_only_while_it_runs(self):
        self.jobs("lead-1")
        slot = self.bus / ".watchdog-state" / "squad-slot"
        r = self.squad([f"sh -c 'test -s {slot} && echo held'"], thread=False)
        self.assertIn("held", r.stdout, r.stderr)
        self.assertFalse(slot.exists())

    def test_one_round_at_a_time(self):
        state = self.bus / ".watchdog-state"
        state.mkdir()
        with open(state / "squad.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.refused([AGREE], "another squad round")

    def test_stopping_the_round_kills_its_seats(self):
        late, up = self.home / "late", self.home / "up"
        args = [sys.executable, str(HIVE), "squad", "q", "--roster",
                str(self.roster(f"sh -c 'touch {up}; sleep 3; touch {late}'"))]
        p = subprocess.Popen(args, env=self.env, cwd=str(self.home), stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        for _ in range(100):
            if up.exists():
                break
            time.sleep(0.1)
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=10)
        time.sleep(3.5)
        self.assertTrue(up.exists())
        self.assertFalse(late.exists())

    def test_lead_loop_waits_for_the_slot(self):
        state = self.bus / ".watchdog-state"
        state.mkdir()
        prompt = self.home / "lead.md"
        prompt.write_text("job\n")
        status = self.home / "status"
        status.write_text("")
        env = dict(self.env, STATE_DIR=str(state), WATCHDOG_LOG=str(self.home / "wd.log"),
                   LEAD_DRY_RUN="1", LEAD_PROMPT=str(prompt), CLAUDE_STATUS_FILE=str(status),
                   NIGHT_START="2500", NIGHT_END="0000", LEAD_MIN_FREE_GB="0", LEAD_MIN_GAP="0")

        def lead():
            return subprocess.run(["zsh", str(REAL / "claude-lead.sh")], env=env,
                                  capture_output=True, text=True, timeout=60).stdout

        (state / "squad-slot").write_text(f"{os.getpid()}\n")
        self.assertIn("a hive squad round is running", lead())
        dead = subprocess.Popen(["true"])
        dead.wait()
        (state / "squad-slot").write_text(f"{dead.pid}\n")
        self.assertIn("would start", lead())

if __name__ == "__main__":
    unittest.main()
