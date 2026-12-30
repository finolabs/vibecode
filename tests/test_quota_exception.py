"""Exercise the quota turn, route, ledger and away grant in an isolated data root."""
# select-tests: reads scripts/quota_turn_hook.py
# select-tests: reads scripts/quota_turn.py
# select-tests: reads scripts/typed_delegate.py
# select-tests: reads scripts/quota_probe.py
# select-tests: reads skills/delegate/scripts/route_pick.py
# select-tests: reads skills/delegate/scripts/ledger.py
# select-tests: reads skills/delegate/scripts/afk.py

from datetime import datetime, timedelta, timezone
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.data_root_fixture import account
from tests.decision_matrix_fixture import ROOT, dm, host, reading, rp, stamp

DELEGATE = ROOT / "skills/delegate/scripts"
HOOK = ROOT / "scripts/quota_turn_hook.py"
SESSION = "fixture-session"
TAGGED = ("<command-message>finolabs-vibecode:delegate</command-message>\n"
          "<command-name>/finolabs-vibecode:delegate</command-name>\n"
          "<command-args>allow the synthetic install</command-args>")
FRAMES = ("Another Claude session sent a message:", "<cross-session-message>", "<agent-message>",
          "<task-notification>", "<system-reminder>")
SOURCES = ("system", "loop_wakeup", "schedule_wakeup", "poll_event")
CHOICE = ("--route-by", "user", "--reason", "user-choice")
MODEL = "gpt-6.2-sol"


class QuotaExceptionTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = account(self, Path(scratch.name) / "home")
        self.root = self.home / ".finolabs/vibecode"
        self.state = self.root / "state"
        (self.state / "quota").mkdir(parents=True)
        for folder in (self.home / ".finolabs", self.root, self.state, self.state / "quota"):
            folder.chmod(0o700)
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "FNL_WORKTREE_CLEAN": "manual",
                    "CLAUDE_PLUGIN_ROOT": str(ROOT), "CLAUDE_CODE_SESSION_ID": SESSION}
        self.repo = self.checkout("first")
        self.current = datetime.now(timezone.utc).replace(microsecond=0)
        self.ledger = self.root / "ledger.jsonl"
        self.mark = self.state / "quota-turn" / (hashlib.sha256(SESSION.encode()).hexdigest() + ".json")
        self.host()
        self.cache()

    def fresh_quota_fixture(self):
        self.enterContext(mock.patch.dict(os.environ, self.env, clear=True))
        self.enterContext(mock.patch.object(dm.quota_probe, "now", return_value=self.current))
        self.enterContext(mock.patch.object(rp, "repository", return_value=None))
        return self.enterContext(mock.patch.object(dm.quota_probe, "read_family"))

    def set_codex_reading_age(self, age, label="default"):
        path = "state/quota/quota.json"
        data = json.loads((self.root / path).read_text())
        data["codex"][label]["measured"] = stamp(self.current - timedelta(minutes=age))
        self.write(path, data)

    def in_process_pick(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(rp.main(["pick", "--level", "2", *args]), 0)
        return output.getvalue().splitlines()

    def in_process_start(self, *flags, agent="codex", model=MODEL):
        import ledger

        args = ledger.build_parser().parse_args([
            "start", "--project", "demo", "--task", "quota fixture", "--kind", "implement",
            "--grade", "medium", "--agent", agent, "--model", model, "--level", "2",
            "--budget", "20", "--checkout", str(self.repo), *CHOICE, *flags,
        ])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            ledger.cmd_start(args)

    def test_writing_a_mark_removes_expired_marks_and_keeps_fresh_ones(self):
        self.prompt("/delegate allow this install")
        saved = json.loads(self.mark.read_text())
        old = self.mark.with_name("a" * 64 + ".json")
        fresh = self.mark.with_name("b" * 64 + ".json")
        self.write(old.relative_to(self.root), {**saved, "time": time.time_ns() - 25 * 3600 * 10**9})
        self.write(fresh.relative_to(self.root), saved)

        self.prompt("/delegate allow this install", turn="two")
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())
        self.assertTrue(self.mark.exists())

    def test_pick_refreshes_stale_family_before_choosing_and_keeps_boundary_reading(self):
        read = self.fresh_quota_fixture()
        self.cache(first=0.05, alt=0.80)
        self.set_codex_reading_age(31)
        self.set_codex_reading_age(30, "alt")

        def refresh(*_):
            self.cache(first=0.80, alt=0.80)

        read.side_effect = refresh
        lines = self.in_process_pick()
        read.assert_called_once_with("codex", 30)
        self.assertTrue(any(line.startswith(f"codex {MODEL} ") for line in lines))
        read.reset_mock()
        self.set_codex_reading_age(30)
        self.in_process_pick()
        read.assert_not_called()

        text = (self.root / "host.md").read_text()
        cell = [{"install": "codex", "model": MODEL, "effort": "medium"}]
        self.write("decision-matrix.json", {"schema": 1, "consent": "2026-12-01",
                   "source": {"legacy_digest": dm.legacy_digest(text), "converted": "2026-12-01"},
                   "installs": {install: {"levels": [1, 5]} for install in ("codex", "codexalt", "claude")},
                   "rows": {"implement.fix": {"1-4": cell, "5": {"plan": True, "run": cell}}}})
        self.set_codex_reading_age(31, "alt")
        self.assertTrue(any(line.startswith(f"codex {MODEL} ") for line in
                            self.in_process_pick("--kind", "implement.fix")))
        read.assert_not_called()

    def test_pick_drops_stale_install_and_keeps_other_install_and_no_limits(self):
        read = self.fresh_quota_fixture()
        self.cache(first=0.80, alt=0.80)
        self.set_codex_reading_age(31)
        self.write("state/quota/backoff.json", {"claude": {"default": {
            "retry_after": stamp(self.current + timedelta(days=6, hours=1)), "error": "no-limits"}}})
        lines = self.in_process_pick()
        read.assert_called_once_with("codex", 30)
        self.assertIn("drop codex: quota unread", lines)
        self.assertTrue(any(line.startswith(f"codexalt {MODEL} ") for line in lines))
        self.assertTrue(any(line.startswith("claude ") for line in lines))

    def test_start_refuses_stale_install_until_refresh_or_owner_exception(self):
        read = self.fresh_quota_fixture()
        self.cache(first=0.80)
        self.set_codex_reading_age(31)
        with self.assertRaises(SystemExit) as refused:
            self.in_process_start()
        self.assertEqual(str(refused.exception),
                         "ledger: refused: quota unread; run quota_probe.py read --family codex")
        read.assert_called_once_with("codex", 30)
        self.assertFalse(self.ledger.exists())
        self.prompt("/delegate allow this install")
        self.in_process_start("--quota-exception", "codex")
        self.assertEqual(self.starts()[-1]["quota_exception"], "owner")
        read.reset_mock()
        read.side_effect = lambda *_: self.cache(first=0.80)
        self.in_process_start()
        read.assert_called_once_with("codex", 30)
        self.assertEqual(self.starts()[-1]["quota_start"]["measured"],
                         stamp(self.current - timedelta(minutes=2)))
        read.reset_mock()
        self.in_process_start()
        read.assert_not_called()

    def test_missing_reading_and_probe_off_or_unresolved(self):
        read = self.fresh_quota_fixture()
        (self.root / "state/quota/quota.json").unlink()
        self.assertIn("drop codex: quota unread", self.in_process_pick())
        with self.assertRaisesRegex(SystemExit, "quota unread"):
            self.in_process_start()
        read.reset_mock()
        self.host(probe=False)
        self.assertTrue(any(line.startswith(f"codex {MODEL} ") for line in self.in_process_pick()))
        self.in_process_start()
        self.host()
        self.write("settings.json", "{")
        self.assertNotIn("drop codex: quota unread", self.in_process_pick())
        self.in_process_start()
        read.assert_not_called()

    def test_start_accepts_no_plan_limits_without_reading(self):
        read = self.fresh_quota_fixture()
        (self.root / "state/quota/quota.json").unlink()
        self.write("state/quota/backoff.json", {"claude": {"default": {
            "retry_after": stamp(self.current + timedelta(days=6, hours=1)), "error": "no-limits"}}})
        self.in_process_start(agent="claude", model="claude-sonnet-5-6")
        read.assert_not_called()
        self.assertEqual(self.starts()[-1]["agent"], "claude")

    def test_pick_and_start_read_a_day_old_no_limits_install_and_keep_it_when_that_fails(self):
        read = self.fresh_quota_fixture()
        self.cache(first=0.80)
        self.write("state/quota/backoff.json", {"claude": {"default": {
            "retry_after": stamp(self.current + timedelta(days=6)), "error": "no-limits"}}})
        self.assertTrue(any(line.startswith("claude ") for line in self.in_process_pick()))
        read.assert_called_once_with("claude", 30)
        read.reset_mock()
        self.in_process_start(agent="claude", model="claude-sonnet-5-6")
        read.assert_called_once_with("claude", 30)
        read.reset_mock()
        self.in_process_start()  # another family's start reads nothing for it
        read.assert_not_called()

    def checkout(self, name):
        folder = self.home / name
        git = folder / ".git"
        (git / "refs/heads").mkdir(parents=True)
        (git / "objects").mkdir()
        (git / "HEAD").write_text("ref: refs/heads/fixture\n")
        (git / "config").write_text(f'[remote "origin"]\n\turl = https://github.com/example/{name}.git\n')
        return folder

    def write(self, path, data):
        file = self.root / path
        file.write_text(data if isinstance(data, str) else json.dumps(data))
        file.chmod(0o600)

    def host(self, mode="suggest", *, probe=True):
        lines = ("codex: levels 1-5; model gpt-6.2-sol", "codexalt: levels 1-5; model gpt-6.2-sol",
                 "claude: levels 1-5")
        quota = "## Quota probe\n- Quota probe: off\n"
        if probe:
            quota = "## Quota probe\n- Quota probe: on\n- Date: 2026-12-01\n- Agents: codex, claude\n"
            for family in ("codex", "claude"):
                executable = f"/opt/synthetic/{family}"
                quota += (f"- Executable {family}: {executable}\n- Resolved {family}: {executable}\n"
                          f"- Resolved digest {family}: {hashlib.sha256(executable.encode()).hexdigest()}\n")
            quota += (f"- Codex home: default: {self.home / '.codex'}\n- Codex home: alt: /opt/synthetic/alt\n"
                      "- Claude config: default: /opt/synthetic/claude-home\n- Weekly floor: codex/default=25\n")
        self.write("host.md", host(lines) + quota + f"\n## Delegation mode\n{mode}\n\n## afk\n- Hosts: Claude Code\n")

    def cache(self, *, first=0.05, alt=0.05, claude=0.75):
        time = stamp(self.current - timedelta(minutes=2))
        reset = stamp(self.current + timedelta(hours=2))

        def entry(source, name, window, remaining, end):
            return {"measured": time, "source": source, "groups": [
                {"name": name, "window": window, "remaining_fraction": remaining, "reset_time": end}]}

        week = stamp(self.current + timedelta(days=2))
        self.write("state/quota/quota.json", {
            "codex": {label: entry("codex-rate-limits", "codex", "weekly", left, week)
                      for label, left in (("default", first), ("alt", alt))},
            "claude": {"default": entry("claude-usage", "session", "5h", claude, reset)},
        })

    def run_cli(self, script, *args, cwd=None, stdin="", env=None):
        return subprocess.run([sys.executable, "-I", str(script), *args], input=stdin, text=True, capture_output=True,
                              cwd=cwd or self.repo, env=env if env is not None else self.env, timeout=12)

    def prompt(self, text, turn="one", **event):
        payload = {"hook_event_name": "UserPromptSubmit", "session_id": SESSION, "prompt": text}
        if turn is not None:
            payload["prompt_id"] = turn
        result = self.run_cli(HOOK, stdin=json.dumps({**payload, **event}))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def pick(self, *flags, **kwargs):
        return self.run_cli(DELEGATE / "route_pick.py", "pick", "--level", "2", *flags, **kwargs)

    def start(self, *flags, **kwargs):
        return self.run_cli(DELEGATE / "ledger.py", "start", "--project", "demo", "--task", "quota fixture",
                            "--kind", "implement", "--grade", "medium", "--agent", "codex",
                            "--model", MODEL, "--level", "2", "--budget", "20", *CHOICE, *flags, **kwargs)

    def afk(self, *args, **kwargs):
        result = self.run_cli(DELEGATE / "afk.py", *args, **kwargs)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def grant(self):
        self.afk("log", "--kind", "decision", "--reason", "finish the approved work", "--quota-install", "codex")

    def starts(self):
        return [json.loads(line) for line in self.ledger.read_text().splitlines()
                if json.loads(line)["event"] == "start"]

    def assert_started(self, result, source):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.starts()[-1]["quota_exception"], source)

    def test_typed_forms_each_mark_all_modes_and_store_only_digests_and_time(self):
        prompts = ("/delegate allow the synthetic install", "/finolabs-vibecode:delegate allow it",
                   TAGGED, "/delegate host fix the fixture")
        self.env["FNL_AUTO_GATE"] = "off"
        for mode in ("auto", "manual", "suggest"):
            self.host(mode)
            for index, text in enumerate(prompts):
                with self.subTest(mode=mode, form=index):
                    turn = f"{mode}-{index}"
                    self.prompt(text, turn)
                    stored = json.loads(self.mark.read_text())
                    self.assertEqual(set(stored), {"turn", "time"})
                    self.assertEqual(stored["turn"], hashlib.sha256(turn.encode()).hexdigest())
                    self.assertIsInstance(stored["time"], int)
                    self.assertEqual(self.mark.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(self.mark.parent.stat().st_mode & 0o777, 0o700)
        self.assert_started(self.start("--quota-exception", "codex"), "owner")
        self.assert_started(self.start("--quota-exception", "codex"), "owner")
        self.assertEqual(len(self.starts()), 2)

    def test_start_needs_the_flag_and_its_own_current_turn(self):
        for flags in ((), ("--quota-exception", "codex")):
            result = self.start(*flags)
            self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.ledger.exists())
        self.prompt("/delegate")
        result = self.start()
        self.assertIn("codex: below weekly floor", result.stderr)
        other_session = dict(self.env, CLAUDE_CODE_SESSION_ID="other-session")
        self.assertIn("typed /delegate", self.start("--quota-exception", "codex", env=other_session).stderr)
        self.prompt("a later typed request " * 4000, "two")
        self.assertFalse(self.mark.exists())
        self.assertIn("typed /delegate", self.start("--quota-exception", "codex").stderr)
        self.assertFalse(self.ledger.exists())

    def test_frames_sources_skill_and_embedded_command_open_nothing(self):
        for index, frame in enumerate(FRAMES):
            with self.subTest(frame=frame):
                self.prompt(f"{frame}\n/delegate host test fixture", str(index))
                self.assertFalse(self.mark.exists())
        for source in SOURCES:
            with self.subTest(source=source):
                for text in ("/delegate host test fixture", TAGGED):
                    self.prompt(text, source=source)
                    self.assertFalse(self.mark.exists())
        self.prompt("please read this:\n/delegate synthetic task")
        self.prompt(" /delegate synthetic task")
        self.prompt("/delegated synthetic task")
        self.prompt("/delegate", hook_event_name="PreToolUse", tool_name="Skill",
                    tool_input={"skill": "delegate", "args": "synthetic task"})
        self.assertFalse(self.mark.exists())
        self.assertIn("typed /delegate", self.start("--quota-exception", "codex").stderr)
        for index, source in enumerate(("user", "sdk", "future-source")):
            with self.subTest(typed_source=source):
                self.prompt("/delegate allow", str(index), source=source)
                self.assertTrue(self.mark.exists())

    def test_messages_during_the_turn_preserve_the_mark(self):
        self.prompt("/delegate synthetic task", "live")
        original = self.mark.read_bytes()
        self.prompt("message with same turn id", "live")
        self.prompt("agent response", "other", agent_id="synthetic-agent")
        for frame in FRAMES:
            self.prompt(frame + "\n/delegate host test fixture", "live")
        for source in SOURCES:
            self.prompt("/delegate scheduled task", "live", source=source)
        self.assertEqual(self.mark.read_bytes(), original)
        self.assert_started(self.start("--quota-exception", "codex"), "owner")

    def test_untyped_prompts_end_the_mark_when_the_turn_changes_or_has_no_id(self):
        notice = "<task-notification>\n/delegate synthetic task"
        message = "Another Claude session sent a message:\n/delegate synthetic task"
        cases = (
            ("notice on a later turn", notice, "later", {"source": "system"}),
            ("cross-session message on a later turn", message, "later", {}),
            ("notice with no prompt id", notice, None, {"source": "system"}),
        )
        for label, prompt, turn, event in cases:
            with self.subTest(label=label):
                self.prompt("/delegate synthetic task", "live")
                self.assertTrue(self.mark.exists())
                self.prompt(prompt, turn, **event)
                self.assertFalse(self.mark.exists())
                self.assertIn("typed /delegate", self.start("--quota-exception", "codex").stderr)

    def test_root_and_invalid_input_fail_silently_and_state_error_clears_the_mark(self):
        result = self.run_cli(HOOK, stdin="not json")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        payload = dict(hook_event_name="UserPromptSubmit", session_id=SESSION, prompt_id="one", prompt="/delegate")
        result = self.run_cli(HOOK, stdin=json.dumps(payload), env=dict(self.env, CLAUDE_PLUGIN_ROOT=str(self.home)))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse(self.mark.exists())
        self.prompt("/delegate", prompt_id=None)
        self.assertFalse(self.mark.exists())
        self.prompt("/delegate")
        self.mark.write_text("invalid fixture")
        self.prompt("/delegate", "two")
        self.assertFalse(self.mark.exists())

    def test_router_and_ledger_pass_only_the_named_install_and_pass_the_weekly_floor(self):
        self.cache(first=0.15, alt=0.04)
        self.assertIn("typed /delegate", self.pick("--quota-exception", "codex").stderr)
        standard = self.pick()
        self.assertIn("drop codex: below weekly floor", standard.stdout)
        self.assertIn("codex: below weekly floor", self.start().stderr)
        self.prompt("/delegate proceed with the named install")
        selected = self.pick("--quota-exception", "codex")
        self.assertEqual(selected.returncode, 0, selected.stderr)
        self.assertIn(f"codex {MODEL} ", selected.stdout)
        self.assertIn("drop codexalt: out of quota", selected.stdout)
        wrong = self.start("--install", "codexalt", "--quota-exception", "codex")
        self.assertIn("must name this dispatch's install", wrong.stderr)
        self.assert_started(self.start("--quota-exception", "codex"), "owner")

    def test_confirmed_matrix_picks_the_same_routed_tuple_as_the_ledger(self):
        self.cache(alt=0.04)
        text = (self.root / "host.md").read_text()
        cell = [{"install": install, "model": MODEL, "effort": "medium"} for install in ("codex", "codexalt")]
        self.write("decision-matrix.json", {"schema": 1, "consent": "2026-12-01",
                   "source": {"legacy_digest": dm.legacy_digest(text), "converted": "2026-12-01"},
                   "installs": {install: {"levels": [1, 5]} for install in ("codex", "codexalt", "claude")},
                   "rows": {"implement.fix": {"1-4": cell, "5": {"plan": True, "run": cell}}}})
        self.prompt("/delegate named install")
        flags = ("--quota-exception", "codex")
        selected = self.pick("--kind", "implement.fix", *flags)
        self.assertEqual(selected.returncode, 0, selected.stderr)
        self.assertIn(f"codex {MODEL} effort=medium why=matrix-row", selected.stdout)
        self.assertIn("drop codexalt: out of quota", selected.stdout)
        self.assert_started(self.start("--shape", "fix", "--effort", "medium", *flags), "owner")
        self.assertEqual(self.starts()[-1]["step"], "run.c1.m0.e0")
        self.assertIn("effort not listed", self.start("--shape", "fix", "--effort", "high", *flags).stderr)

    def test_zero_and_recorded_quota_still_refuse_both_paths(self):
        self.prompt("/delegate proceed")
        self.cache(first=0)
        self.assertIn("drop codex: out of quota", self.pick("--quota-exception", "codex").stdout)
        self.assertIn("codex: out of quota", self.start("--quota-exception", "codex").stderr)
        self.cache(first=0.0001)  # A positive fraction below the display precision is still positive.
        self.assertIn(f"codex {MODEL} ", self.pick("--quota-exception", "codex").stdout)
        first = dict(event="start", id="older-run", agent="codex", install="codex", model=MODEL,
                     ts=stamp(self.current - timedelta(minutes=3)), project="demo", task="older task",
                     kind="implement", grade="medium", reason="routing")
        finish = dict(event="finish", id=first["id"], outcome="quota", rework_rounds=0,
                      ts=stamp(self.current - timedelta(minutes=1)))
        self.write("ledger.jsonl", "".join(json.dumps(row) + "\n" for row in (first, finish)))
        for result in (self.pick("--quota-exception", "codex"), self.start("--quota-exception", "codex")):
            self.assertIn("(recorded run)", result.stdout + result.stderr)
        self.assertEqual(len(self.starts()), 1)

    def test_live_rate_limit_marker_still_refuses_both_paths(self):
        self.cache(claude=0.05)
        self.prompt("/delegate proceed")
        flags = ("--quota-exception", "claude")
        self.write("state/quota/limits.json", {"claude": stamp(self.current - timedelta(minutes=1))})
        self.assertIn("drop claude: out of quota", self.pick(*flags).stdout)
        result = self.start("--agent", "claude", "--model", "claude-sonnet-5-5", *flags)
        self.assertIn("claude: out of quota", result.stderr)
        self.assertFalse(self.ledger.exists())

    def test_committee_coordinator_seat_with_an_exception_still_checks_zero(self):
        text = (self.root / "host.md").read_text()
        self.write("decision-matrix.json", {"schema": 1, "consent": "2026-12-01",
                   "source": {"legacy_digest": dm.legacy_digest(text), "converted": "2026-12-01"},
                   "installs": {install: {"levels": [1, 5]} for install in ("codex", "codexalt", "claude")},
                   "rows": {"advisor": {"1-5": [{"install": "claude", "model": "claude-sonnet-5-5",
                                                "effort": "medium"}]}}})
        self.prompt("/delegate named install")
        flags = ("--kind", "committee", "--seat", "coordinator", "--coordinator", "codex",
                 "--effort", "medium", "--quota-exception", "codex")
        self.assert_started(self.start(*flags), "owner")
        self.assertEqual(self.starts()[-1]["seat"], "coordinator")
        self.cache(first=0)
        result = self.start(*flags)
        self.assertIn("codex: out of quota", result.stderr)
        self.assertEqual(len(self.starts()), 1)

    def test_antigravity_exception_uses_the_install_and_model_pool(self):
        lookup = {"quota_exception": "antigravity"}
        evidence = [reading("antigravity", "default", five=4, pool="gemini")]
        self.assertEqual(dm.quota_of(evidence, "antigravity", "gemini-4-carbon"), "out")
        self.assertEqual(dm.quota_of(evidence, "antigravity", "gemini-4-carbon", **lookup), "ok")
        exhausted = [reading("antigravity", "default", five=0, pool="gemini")]
        self.assertEqual(dm.quota_of(exhausted, "antigravity", "gemini-4-carbon", **lookup), "out")

    def test_disabled_probe_cannot_mark_or_allow_an_exception(self):
        self.host(probe=False)
        self.prompt("/delegate")
        self.assertFalse(self.mark.parent.exists())
        self.host()
        self.prompt("/delegate", "two")
        off = dict(self.env, FNL_QUOTA_PROBE="off")
        for result in (self.pick("--quota-exception", "codex", env=off),
                       self.start("--quota-exception", "codex", env=off)):
            self.assertIn("needs the quota probe on", result.stderr)
        self.env["FNL_QUOTA_PROBE"] = "off"
        self.prompt("/delegate", "two")
        self.assertFalse(self.mark.exists())
        self.assertFalse(self.ledger.exists())
        started = self.start(env=off)
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertNotIn("quota_exception", self.starts()[-1])

    def test_disabled_probe_preserves_standard_routing_below_the_weekly_floor(self):
        self.cache(first=0.15)
        self.assertIn("drop codex: below weekly floor", self.pick().stdout)
        self.assertIn("codex: below weekly floor", self.start().stderr)
        off = dict(self.env, FNL_QUOTA_PROBE="off")
        with self.subTest(operation="pick"):
            selected = self.pick(env=off)
            self.assertEqual(selected.returncode, 0, selected.stderr)
            self.assertIn(f"codex {MODEL} ", selected.stdout)
        with self.subTest(operation="start"):
            started = self.start(env=off)
            self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
            self.assertNotIn("quota_exception", self.starts()[-1])

    def test_away_decision_is_repository_and_install_bound_and_consumed_once(self):
        other = self.checkout("second")
        self.afk("start", "--repo", str(self.repo), "--repo", str(other))
        self.grant()
        flags = ("--quota-exception", "codex")
        self.assertIn("live afk grant", self.pick(*flags, cwd=other).stderr)
        self.assertIn("live afk grant", self.start(*flags, "--checkout", str(other)).stderr)
        self.assertIn("live afk grant", self.pick("--quota-exception", "codexalt").stderr)
        for _ in range(2):
            self.assertIn(f"codex {MODEL} ", self.pick(*flags).stdout)
        self.assert_started(self.start(*flags), "afk")
        grant = json.loads((self.state / "autopilot/log.jsonl").read_text().splitlines()[-1])
        self.assertEqual((grant["quota_install"], grant["note"]), ("codex", "finish the approved work"))
        self.assertEqual(self.starts()[0]["quota_grant"], grant["quota_grant"])
        self.assertIn("live afk grant", self.start(*flags).stderr)
        self.assertEqual(len(self.starts()), 1)

    def test_away_grant_dies_with_its_lease_and_a_refused_start_does_not_spend_it(self):
        self.afk("start")
        self.grant()
        flags = ("--quota-exception", "codex")
        self.assertNotEqual(self.start(*flags, "--model", "invalid-model").returncode, 0)
        self.assertIn(f"codex {MODEL} ", self.pick(*flags).stdout)
        self.afk("stop", "--all")
        self.assertIn("live afk grant", self.start(*flags).stderr)
        self.afk("start")
        self.assertIn("live afk grant", self.start(*flags).stderr)
        self.assertFalse(self.ledger.exists())

    def test_review_routing_does_not_use_the_quota_exception(self):
        args = ("--kind", "code-review", "--author", "claude")
        before = self.pick(*args)
        self.prompt("/delegate")
        after = self.pick(*args)
        self.assertEqual((before.returncode, before.stdout, before.stderr),
                         (after.returncode, after.stdout, after.stderr))
        self.assertIn("outside reviews", self.pick(*args, "--quota-exception", "codex").stderr)
        review = self.start("--kind", "review", "--review-kind", "code", "--author", "claude",
                            "--quota-exception", "codex")
        self.assertIn("does not apply to reviews", review.stderr)

    def test_base_merge_pick_and_start_still_require_the_authors_family(self):
        self.prompt("/delegate")
        flags = ("--quota-exception", "codex")
        denied = self.pick("--kind", "base-merge", "--author", "claude", *flags)
        self.assertIn("drop codex: not the author family", denied.stdout)
        selected = self.pick("--kind", "base-merge", "--author", "codex", *flags)
        install, model, *_ = selected.stdout.splitlines()[0].split()
        self.assertEqual(install, "codex", selected.stderr)
        result = self.start("--pick-kind", "base-merge", "--author", "codex", "--model", model, *flags)
        self.assert_started(result, "owner")

    def test_shared_workspace_warning_names_the_installs_without_changing_verdicts(self):
        quota = self.state / "quota"
        before = {path.name: path.read_bytes() for path in quota.iterdir()}
        status = self.run_cli(ROOT / "scripts/quota_probe.py", "status")
        warning = "codex/alt, codex/default look like the same account or workspace"
        self.assertEqual(status.stdout.count(warning), 1)
        self.assertIn(f"drop codex: below weekly floor; {warning}", self.pick().stdout)
        self.assertIn(f"codex: below weekly floor; {warning}", self.start().stderr)
        self.assertEqual({path.name: path.read_bytes() for path in quota.iterdir()}, before)
        self.cache(alt=0.06)
        self.assertNotIn(warning, self.pick().stdout)
        self.assertIn("drop codex: below weekly floor", self.pick().stdout)


if __name__ == "__main__":
    unittest.main()
