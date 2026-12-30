"""Every quota decision rests on replies received during the same command: synthetic homes and fake programs only."""
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from tests import quota_fixture
from tests import test_quota_probe as tq

qp, dr = tq.qp, tq.dr
ROOT = tq.ROOT
NO_USAGE_LINES = "API billing"


def claude_reply(session=17, week=10, *, text=None, turns=0):
    """One `/usage` reply; `session` and `week` are used percents, `text` replaces the usage lines."""
    current = datetime.now(timezone.utc)

    def line(name, used, delta):
        reset = current + delta
        return (f"Current {name}: {used}% used · resets {tq.month(reset)} {reset.day} at "
                f"{reset.hour % 12 or 12}:{reset.minute:02d}{'am' if reset.hour < 12 else 'pm'} (UTC)")
    if text is None:
        text = "\n".join((line("session", session, timedelta(hours=2)), line("week (all models)", week, timedelta(days=3)),
                          line("week (Fable)", week, timedelta(days=3))))
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": turns,
                       "total_cost_usd": 0, "result": text}).encode()


def codex_reply(five=17, week=10):
    current = time.time()
    return json.dumps({"id": 2, "result": {"rateLimits": {
        "primary": {"usedPercent": five, "windowDurationMins": 300, "resetsAt": int(current + 7200)},
        "secondary": {"usedPercent": week, "windowDurationMins": 10080, "resetsAt": int(current + 3 * 86400)}}}}).encode()


class OnDemandTest(unittest.TestCase):
    fake = tq.QuotaTest.fake
    configure = tq.QuotaTest.configure

    def setUp(self):
        tq.QuotaTest.setUp(self)
        self.calls, self.lock = [], threading.Lock()
        self.replies = {}

    def installs(self, *agents, extra=()):
        entries = {agent: self.fake(agent) for agent in agents}
        for name in extra:
            folder = self.home / f".claude-{name}"
            folder.mkdir(mode=0o700)
            entries["claude"]["configs"][name] = str(folder)
        self.configure(entries)

    def command(self, agent, entry, label, admit=None, *, models=False, renew=False):
        """The program seam: answers from `self.replies` and records each call."""
        with admit() if admit else contextlib.nullcontext():
            with self.lock:
                self.calls.append((agent, label, "models" if models else "renew" if renew else "usage"))
                answers = self.replies.get((agent, label, "models") if models else (agent, label), [])
                answer = answers.pop(0) if isinstance(answers, list) and answers else answers
        if models and not answer:
            raise OSError("no list")
        if renew:
            return b"OK"
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return answer()
        if not answer:
            raise OSError("execution")
        return answer

    def live(self, *argv):
        """Run one probe command as its own process would: with no reply remembered."""
        qp.forget()
        self.calls.clear()
        with mock.patch.object(qp, "command", self.command), mock.patch.object(sys, "argv", ["quota_probe.py", *argv]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(qp.main(), 0)
        return out.getvalue()

    def contradict(self, *, spent):
        """Old state of every removed kind, each saying the opposite of the live reply."""
        current = datetime.now(timezone.utc)
        ago, ahead = qp.stamp(current - timedelta(minutes=2)), qp.stamp(current + timedelta(hours=4))
        left = .01 if spent else .99
        entry = {"measured": ago, "source": "claude-usage", "groups": [
            qp.group("session", "5h", left, ahead), qp.group("week-all", "weekly", left, ahead),
            qp.group("week-model", "weekly", left, ahead)]}
        backoff = ({"retry_after": ahead, "error": "execution"} if spent else
                   {"retry_after": qp.stamp(current + timedelta(days=6, hours=23)), "error": "no-limits"})
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, "quota.json", {"claude": {"default": entry}})
            qp.write_json(folder, "backoff.json", {"claude": {"default": backoff}})
            qp.write_json(folder, "limits.json", {"claude": ago} if spent else {})
        if spent:
            started = qp.stamp(current - timedelta(minutes=20))
            dr.write_data("ledger.jsonl", "".join(json.dumps(row) + "\n" for row in (
                {"event": "start", "id": "d1", "ts": started, "agent": "claude", "install": "claude", "model": "opus"},
                {"event": "finish", "id": "d1", "ts": ago, "status": "partial", "ended_on": "quota",
                 "quota_end": {"measured": ago, "groups": entry["groups"]}})).encode())

    def test_old_state_never_beats_the_live_reply(self):
        self.installs("claude")
        for spent in (True, False):
            self.contradict(spent=spent)
            reply = claude_reply(17, 10) if spent else claude_reply(99, 10)
            left = "83%" if spent else "1%"
            for argv in (("status",), ("read", "--family", "claude"), ("read", "--family", "claude", "--max-age-minutes", "600")):
                with self.subTest(old_state_spent=spent, argv=argv):
                    self.replies = {("claude", "default"): reply}
                    out = self.live(*argv)
                    self.assertIn(f"session 5h: {left} remaining", out)
                    self.assertNotIn("no plan limits", out)
                    self.assertNotIn("rate-limit marker", out)
                    self.assertEqual(self.calls, [("claude", "default", "usage")])

    def test_installs_are_read_side_by_side_once_per_command(self):
        self.installs("claude", "codex", extra=("work",))
        together = threading.Barrier(3, timeout=10)  # breaks, and fails the reads, unless all three run at once

        def after(reply):
            def answer():
                together.wait()
                return reply
            return answer

        self.replies = {("claude", "default"): after(claude_reply()), ("claude", "work"): after(claude_reply(50)),
                        ("codex", "default"): after(codex_reply())}
        out = self.live("status")
        self.assertEqual(out.count(": measured "), 3, out)
        self.assertEqual(len(self.calls), 3)
        with mock.patch.object(qp, "command", self.command):
            qp.read_installs([("claude", "default"), ("codex", "default")])  # the same process asks nothing again
        self.assertEqual(len(self.calls), 3)

    def test_a_failed_read_is_tried_twice_and_the_next_command_asks_again(self):
        self.installs("codex", "agy")
        for failure, reason in ((OSError("synthetic /private/path"), "execution"), (TimeoutError("timeout"), "timeout"),
                                (OverflowError("output-limit"), "output-limit"), (b"not json", "parse"),
                                (qp.ProgramRefused("mode"), "mode")):
            with self.subTest(reason=reason):
                self.replies = {("codex", "default"): [failure, failure]}
                self.assertEqual(self.live("read", "--family", "codex"), f"Quota codex/default: unverified; reason {reason}\n")
                self.assertEqual(self.calls, [("codex", "default", "usage")] * 2)
                self.replies = {("codex", "default"): codex_reply()}
                self.assertIn("codex 5h: 83% remaining", self.live("read", "--family", "codex"))
                self.assertEqual(self.calls, [("codex", "default", "usage")])
        self.replies = {("codex", "default"): [OSError("once"), codex_reply()]}
        self.assertIn("codex 5h: 83% remaining", self.live("read", "--family", "codex"))
        self.assertEqual(len(self.calls), 2)

    def test_two_sessions_reading_at_once_both_get_their_answer(self):
        self.installs("claude")
        together, results = threading.Barrier(2, timeout=10), []
        entry = qp.config()["claude"]

        def command(*args, **options):
            raw = self.command(*args, **options)
            together.wait()
            return raw

        self.replies = {("claude", "default"): claude_reply()}
        with mock.patch.object(qp, "command", command):
            # `ask` lies below the per-process memory, so two threads stand for two sessions.
            threads = [threading.Thread(target=lambda: results.append(
                qp.ask("claude", "default", entry, lambda: True))) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(20)
        self.assertEqual([reply.state for reply in results], ["read", "read"])
        self.assertEqual(len(self.calls), 2)

    def test_a_lock_held_by_another_session_is_waited_for(self):
        self.installs("codex")
        self.replies = {("codex", "default"): codex_reply()}
        held, release = threading.Event(), threading.Event()

        def hold():
            with qp.state_folder(create=True):
                held.set()
                release.wait(10)

        holder = threading.Thread(target=hold)
        holder.start()
        held.wait(10)
        threading.Timer(.3, release.set).start()
        try:
            self.assertIn(": measured ", self.live("status"))
        finally:
            release.set()
            holder.join(10)

    def test_a_claude_reply_without_usage_lines(self):
        self.installs("claude")
        pair = ("claude", "default")
        unlimited = "Quota claude/default: no plan limits (no reading)\n"
        failed = "Quota claude/default: unverified; reason no usage lines\n"
        # An install that has never shown plan limits is billed through the API.
        self.replies = {pair: claude_reply(text=NO_USAGE_LINES)}
        self.assertEqual(self.live("status"), unlimited)
        self.assertEqual(len(self.calls), 1)
        # A reply that names a subscription is a failed reading, also after its second try.
        self.replies = {pair: claude_reply(text="You are using your subscription")}
        self.assertEqual(self.live("status"), failed)
        self.assertEqual(self.calls, [(*pair, "usage"), (*pair, "usage")])
        # Usage lines this version cannot read prove plan limits as well as readable ones do.
        for shown in (claude_reply(text="Current session: soon"), claude_reply()):
            with self.subTest(shown=shown[-60:]):
                (self.root / "state/quota/installs.json").unlink(missing_ok=True)
                self.replies = {pair: shown}
                self.live("status")
                self.replies = {pair: claude_reply(text=NO_USAGE_LINES)}
                self.assertEqual(self.live("status"), failed)
        # A record that cannot be read proves nothing, so the reply stays a failed reading.
        dr.write_data("state/quota/installs.json", b"{broken")
        self.assertEqual(self.live("status"), failed)

    def test_a_reply_that_ran_a_prompt_is_never_a_reading_and_never_renews(self):
        self.installs("claude")
        self.replies = {("claude", "default"): claude_reply(turns=1)}
        self.assertEqual(self.live("status"), "Quota claude/default: unverified; reason prompt\n")
        self.assertEqual({kind for *_, kind in self.calls}, {"usage"})

    def test_a_removed_install_and_the_off_switch_answer_off(self):
        self.installs("claude", extra=("work",))

        def withdraw():
            dr.write_data("host.md", dr.read_data("host.md").replace(b"- Claude config: work:", b"- Claude config: other:"))
            return claude_reply()

        self.replies = {("claude", "default"): claude_reply(), ("claude", "work"): withdraw}
        out = self.live("status")
        self.assertIn("Quota claude/default: measured", out)
        self.assertIn("Quota claude/work: off\n", out)  # setup removed it while its program ran
        with mock.patch.dict(os.environ, {"FNL_QUOTA_PROBE": "off"}):
            self.assertEqual(self.live("status"), "Quota claude/default: off\nQuota claude/other: off\n")
        self.assertEqual(self.calls, [])

    def test_a_reply_from_a_removed_or_rebound_label_writes_nothing(self):
        self.installs("claude", extra=("work", "next"))
        listed, records = dr.read_data("host.md"), self.root / "state/quota/installs.json"
        work, spare = (f"- Claude config: {name}: {self.home / f'.claude-{name}'}\n".encode() for name in ("work", "next"))
        self.assertIn(work, listed)
        self.assertIn(spare, listed)
        host = listed.replace(spare, b"")
        changes = {"removed": host.replace(work, b""),
                   "rebound": host.replace(work, spare.replace(b" next:", b" work:"))}
        for change, after in changes.items():
            for shown in (claude_reply(), claude_reply(text="Current session: soon")):
                with self.subTest(change=change, shown=shown[-60:]):
                    dr.write_data("host.md", host)
                    records.unlink(missing_ok=True)

                    def answer():
                        dr.write_data("host.md", after)
                        return shown

                    self.replies = {("claude", "default"): claude_reply(), ("claude", "work"): answer}
                    self.assertIn("Quota claude/work: off\n", self.live("status"))
                    self.assertEqual(json.loads(records.read_text()), {"claude": {"default": {"limits": True}}})
                    self.assertNotIn(("claude", "work", "renew"), self.calls)

    def test_only_install_facts_are_stored(self):
        self.installs("claude", "codex", "agy")
        self.replies = {("claude", "default"): claude_reply(), ("codex", "default"): codex_reply(),
                        ("agy", "default"): b"synthetic private reply"}
        out = self.live("status")
        self.assertNotIn("private", out)
        self.assertEqual(os.listdir(self.root / "state/quota"), ["installs.json"])
        self.assertEqual(json.loads((self.root / "state/quota/installs.json").read_text()),
                         {"claude": {"default": {"limits": True}}})
        self.assertEqual(stat.S_IMODE((self.root / "state/quota/installs.json").stat().st_mode), 0o600)

    def test_doctor_and_the_agent_scan_show_the_reply_of_their_own_run(self):
        self.installs("claude")
        self.contradict(spent=True)
        for left in (0.42, 0.63):
            quota_fixture.replies(self.home, {"claude/default": quota_fixture.groups("claude", five=left)})
            for script, args in (("agent_scan.py", ["--host", "codex"]), ("checkup.py", ["--json"])):
                with self.subTest(script=script, left=left):
                    result = subprocess.run([sys.executable, "-I", str(ROOT / "skills/setup/scripts" / script), *args],
                                            cwd=self.base, env={"HOME": str(self.home), "PATH": ""}, text=True,
                                            capture_output=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(f"session 5h: {left:.0%} remaining", result.stdout)

    def test_a_subagent_or_delegated_run_reads_nothing(self):
        self.installs("codex")
        with mock.patch("run_env.refuse_in_worker_mode", side_effect=SystemExit(2)), self.assertRaises(SystemExit):
            self.live("status")
        self.assertEqual(self.calls, [])

    def test_homebrew_numeric_admin_permissions_and_boundaries(self):
        prefix = self.base / "brew"
        prefix.mkdir(mode=0o775)
        (prefix / ".git").mkdir()
        bin_dir = prefix / "bin"
        bin_dir.mkdir(mode=0o775)
        program = bin_dir / "codex"
        program.write_bytes(b"binary fixture")
        program.chmod(0o775)
        # No chown of real files: emulate the stock numeric gid using fstat and
        # lstat on just the fake prefix, retaining the actual component modes.
        fstat, lstat = os.fstat, Path.lstat
        gid = [80]
        def result(info):
            fields = list(info)
            fields[5] = gid[0]
            return os.stat_result(fields)
        def fake_fstat(fd):
            info = fstat(fd)
            if info.st_ino in {lstat(p).st_ino for p in (prefix, bin_dir, program)}:
                return result(info)
            return info
        def fake_lstat(path):
            info = lstat(path)
            return result(info) if qp.in_homebrew(path) else info
        with mock.patch.object(qp, "HOMEBREW_PREFIX", prefix), \
             mock.patch.object(os, "fstat", side_effect=fake_fstat), \
             mock.patch.object(Path, "lstat", fake_lstat):
            self.assertEqual(qp.checked_path(program), b"binary fixture")
            qp.brew_links(program)
            # Inject every individual component's other-group mode, including file.
            for component in (prefix, bin_dir, program):
                for p in (prefix, bin_dir, program):
                    p.chmod(0o755)
                component.chmod(0o775)
                gid[0] = 81
                with self.assertRaises(ValueError):
                    qp.checked_path(program)
                gid[0] = 80
                component.chmod(0o777)
                with self.assertRaises(ValueError):
                    qp.checked_path(program)
                component.chmod(0o755)
            nested = bin_dir / ".git"
            nested.mkdir()
            with self.assertRaises(ValueError):
                qp.checked_path(program)
            nested.rmdir()
            tap = prefix / "Library/Taps/example"
            tap.mkdir(parents=True)
            (tap / ".git").write_text("gitdir: elsewhere")
            tool = tap / "codex"
            tool.write_bytes(b"binary")
            tool.chmod(0o755)
            with self.assertRaises(ValueError):
                qp.checked_path(tool)
            outside = self.base / "outside-tool"
            outside.write_bytes(b"binary")
            outside.chmod(0o755)
            program.unlink()
            program.symlink_to(outside)
            with self.assertRaises(ValueError):
                qp.brew_links(program)
            with self.assertRaises((ValueError, OSError)):
                with mock.patch.dict(os.environ, {"PATH": str(bin_dir)}, clear=True):
                    qp.checked_executable("codex")
            program.unlink()
            program.write_text("#!" + self.interpreter + "\n")
            program.chmod(0o755)
            with self.assertRaises(ValueError):
                with mock.patch.dict(os.environ, {"PATH": str(bin_dir)}, clear=True):
                    qp.checked_executable("codex")
            other = self.base / "clone"
            other.mkdir()
            (other / ".git").mkdir()
            executable = other / "codex"
            executable.write_text("binary")
            executable.chmod(0o755)
            with self.assertRaises(ValueError):
                qp.checked_path(executable)

    def test_homebrew_path_is_checked_at_run_time(self):
        setup = tq.QuotaTest.setup_module(self)
        prefix = self.base / "brew"
        prefix.mkdir()
        (prefix / ".git").mkdir()
        bin_dir = prefix / "bin"
        bin_dir.mkdir()
        program = bin_dir / "codex"
        program.write_bytes(b"binary fixture")
        program.chmod(0o755)
        # Temporary exclusion remains production behavior; only its list is
        # replaced for this synthetic prefix, not the .git exception check.
        resolve = Path.resolve
        def paths(path, *args, **kwargs):
            if str(path) in ("/tmp", "/var/tmp", "/var/folders"):
                return self.base / "forbidden-temp"
            return resolve(path, *args, **kwargs)
        with mock.patch.object(qp, "HOMEBREW_PREFIX", prefix), \
             mock.patch.object(Path, "resolve", paths), \
             mock.patch.dict(os.environ, {"PATH": str(bin_dir)}):
            self.assertEqual(qp.checked_executable("codex"), [str(program)])
            plan, _ = setup.preview(["codex"])
            self.assertNotIn(str(program), setup.render(plan))
            (bin_dir / ".git").mkdir()
            with self.assertRaises(ValueError):
                qp.checked_executable("codex")

    def test_setup_preview_discloses_on_demand_cadence(self):
        setup = tq.QuotaTest.setup_module(self)
        with mock.patch.object(sys, "argv", ["quota_setup.py", "preview", "--agents", "agy"]), \
             mock.patch.object(sys, "stdout", new_callable=io.StringIO) as out:
            self.assertEqual(setup.main(), 0)
        self.assertIn(setup.ON_DEMAND_CONSENT, out.getvalue())
        self.assertIn("- Agents: agy", out.getvalue())
        self.assertNotIn(str(self.bin / "agy"), out.getvalue())
        self.assertNotIn("4 hours", out.getvalue())
        self.assertFalse((self.root / "host.md").exists())
