"""E2a hooks exercise settings-file.md parts 5, 6.3, 8.3 item 6 and 13 item 6."""
# select-tests: reads tests/settings_e2a_fixture.py
import hashlib
import json
import os
import stat
import subprocess
import sys

from tests.settings_e2a_fixture import E2aRoot, LEGACY_ON, MARKER as E2A_MARKER, OFF as E2A_OFF, ON as E2A_ON, REPO, document

from compact_nudge import MESSAGE, THRESHOLD
from compact_stop_hook import STOP
from heavy_gate_hook import MESSAGE as HEAVY_DENIAL


# Launch the actual entry point with only a synthetic account and the existing test injection.
# The fault targets the data root, never a host's own settings.json or a project's settings.
E2A_BOOT = """
import os, runpy, sys, unittest
from pathlib import Path

repo, home, case, script, *args = sys.argv[1:]
sys.dont_write_bytecode = True
sys.path[:0] = [repo, str(Path(script).parent)]
from tests.data_root_fixture import account
home = account(unittest.TestCase(), Path(home))
root = home / ".finolabs/vibecode"
root_info = root.stat()
import settings

if case == "legacy":
    settings.LEGACY_ONLY = True
original_open = os.open

def checked_open(name, flags, *args, **kwargs):
    folder = kwargs.get("dir_fd")
    if name == "settings.json" and folder is not None:
        info = os.fstat(folder)
        if (info.st_dev, info.st_ino) == (root_info.st_dev, root_info.st_ino):
            if case == "legacy":
                print("unexpected settings open", file=sys.stderr)
                raise AssertionError("legacy hook opened settings")
            if case == "unreadable":
                raise PermissionError("synthetic settings fault")
            if case == "swapped" and (root / "replacement.json").exists():
                os.replace(root / "replacement.json", root / "settings.json")
    return original_open(name, flags, *args, **kwargs)

os.open = checked_open
sys.argv = [script, *args]
runpy.run_path(script, run_name="__main__")
"""

BOUNDS = {
    "auto_gate_hook": 2,
    "heavy_gate_hook": 2,
    "compact_stop_hook": 5,
    "compact_nudge": 5,
    "session_start": 10,
}
FAULTS = ("missing", "unreadable", "symlink", "0644", "0640", "swapped", "oversized",
          "invalid", "invalid-bands", "unsupported", "absent-area")


class SettingsHooksE2a(E2aRoot):
    session = "00000000-0000-4000-8000-0000000000b2"

    def setUp(self):
        super().setUp()
        self.repository = self.home / "repository"
        self.repository.mkdir()
        # Code write policy checks Git's ignore rules, which requires a complete repository.
        subprocess.run(["/usr/bin/git", "init", "-q", "-b", "feature/synthetic", str(self.repository)],
                       env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, check=True, timeout=2)
        self.stop_transcript = (self.home / ".gemini/antigravity-cli/brain" / self.session /
                                ".system_generated/logs/transcript_full.jsonl")
        self.stop_transcript.parent.mkdir(parents=True)
        with self.stop_transcript.open("wb") as stream:
            stream.truncate(60000)
        self.nudge_transcript = self.home / ".codex/sessions/synthetic.jsonl"
        self.nudge_transcript.parent.mkdir(parents=True)
        self.nudge_transcript.write_text(json.dumps({"payload": {"type": "token_count", "info": {
            "last_token_usage": {"total_tokens": 810000}, "model_context_window": 1000000}}}) + "\n")
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        (self.state / "consent.json").write_text('{"date":"2026-12-01","retention_days":30}')
        key = hashlib.sha256(self.session.encode()).hexdigest()[:16]
        self.stop_mark = self.state / "compact-stop" / (key + ".json")
        self.nudge_mark = self.state / "compaction-nudge" / key
        self.auto_state = self.state / "auto-gate"

    def run_hook(self, name, fault, payload, *args):
        if fault == "swapped":
            self.place(fault)
        result = subprocess.run(
            [sys.executable, "-I", "-c", E2A_BOOT, str(REPO), str(self.home), fault,
             str(REPO / "scripts" / (name + ".py")), *args],
            cwd=self.repository, env={"HOME": str(self.home), "CLAUDE_PLUGIN_ROOT": str(REPO)},
            input=json.dumps(payload), capture_output=True, text=True, timeout=BOUNDS[name],
        )
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return result.stdout

    def place(self, fault):
        self.path.unlink(missing_ok=True)
        raw = document(**E2A_ON)
        if fault == "missing":
            return
        if fault == "symlink":
            target = self.root / "target.json"
            target.write_text(json.dumps(raw))
            target.chmod(0o600)
            self.path.symlink_to(target)
            return
        if fault == "legacy":
            raw = document(**E2A_OFF)
        elif fault == "oversized":
            raw = b" " * (256 * 1024 + 1)
        elif fault == "invalid":
            raw = b"{"
        elif fault == "invalid-bands":
            raw["compaction_stop"] = {**E2A_ON["compaction_stop"], "nudge_bands": [95, 85]}
        elif fault == "unsupported":
            raw["schema"] = 2
        elif fault == "absent-area":
            raw = document()
        elif fault == "swapped":
            replacement = self.root / "replacement.json"
            replacement.write_text(json.dumps(raw))
            replacement.chmod(0o640)
        self.install(raw, {"0644": 0o644, "0640": 0o640}.get(fault, 0o600))

    def assert_answers(self, fault, *, on):
        auto = self.run_hook("auto_gate_hook", fault, {
            "hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(self.repository),
            "tool_input": {"file_path": str(self.repository / "fixture.py")},
        })
        heavy = self.run_hook("heavy_gate_hook", fault, {
            "tool_name": "Bash", "tool_input": {"command": "synthetic work"},
        })
        stopped = self.run_hook("compact_stop_hook", fault, {
            "invocationNum": 0, "conversationId": self.session, "transcriptPath": str(self.stop_transcript),
        }, "--host", "antigravity", "--event", "PreInvocation")
        nudge = self.run_hook("compact_nudge", fault, {
            "session_id": self.session, "transcript_path": str(self.nudge_transcript),
        }, "--host", "codex")
        start = self.run_hook("session_start", fault, {"source": "startup"})
        self.assertEqual(heavy, HEAVY_DENIAL.decode() if on else "")
        self.assertEqual(stopped, json.dumps(STOP, separators=(",", ":")) + "\n" if on else "{}\n")
        self.assertEqual(nudge, MESSAGE.format(90, "900K", THRESHOLD))
        self.assertEqual(self.nudge_mark.read_text(), "88" if on else "85")
        self.assertIn("Delegation mode: " + ("auto" if on else "suggest") + "\n", start)
        self.assertEqual("coding-router" in start, not on)
        self.assertNotIn("settings invalid:", start)
        self.assertNotIn("stale section:", start)
        events = sorted(self.state.glob("events-*.jsonl"))
        if on:
            self.assertEqual(json.loads(auto)["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertFalse(self.auto_state.exists())
            self.assertEqual(self.stop_mark.read_text(), "60000")
            self.assertEqual(stat.S_IMODE(self.stop_mark.stat().st_mode), 0o600)
            self.assertEqual(len(events), 1)
            rows = [json.loads(line) for line in events[0].read_text().splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["event"], rows[0]["outcome"], rows[0]["result"]),
                             ("heavy_job", "denied", "gate"))
            self.assertNotIn("synthetic work", events[0].read_text())
        else:
            self.assertEqual(auto, "")
            self.assertFalse(self.auto_state.exists())
            self.assertFalse(self.stop_mark.parent.exists())
            self.assertEqual(events, [])
        self.nudge_mark.unlink()  # Start each fault at the first nudge band, not a previous mark.

    def test_e2a_hooks_keep_bounds_and_write_rules_for_refused_files(self):
        self.host(E2A_MARKER + LEGACY_ON)
        before = self.host_path.read_bytes()
        for fault in FAULTS:
            with self.subTest(fault=fault):
                self.place(fault)
                self.assert_answers(fault, on=False)
                self.assertEqual(self.host_path.read_bytes(), before)
                if fault == "swapped":
                    self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
                    self.assertFalse((self.root / "replacement.json").exists())

    def test_activated_hooks_use_valid_settings_within_bounds(self):
        self.host(E2A_MARKER)
        self.place("valid")
        before = self.path.read_bytes()
        self.assert_answers("valid", on=True)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.host_path.read_text(), E2A_MARKER)

    def test_e2a_legacy_only_hooks_ignore_valid_file_without_opening_it(self):
        self.host(E2A_MARKER + LEGACY_ON)
        self.place("legacy")
        before = self.path.read_bytes()
        self.assert_answers("legacy", on=True)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.host_path.read_text(), E2A_MARKER + LEGACY_ON)


"""E2b hook answers, marks and alarm bounds (settings-file.md parts 6.3 and 8.3 item 6)."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from tests.test_settings_states import HEADER, HOST_ON, MARKER, ON, ROOT

SESSION = "36eef0d5-0bbb-426d-9132-6464cb041f1f"
MARK = hashlib.sha256(SESSION.encode()).hexdigest()[:16]
AFK_LEASE_VALUES = {"Hosts": "Claude Code, Codex", "Lease hours": 3, "Quota floor percent": 25,
                    "Third-party instructions": "open", "Default branch": "open", "Excerpts leave the machine": "yes"}
AFK_DECISION = "The user is away under an afk lease:"

BOOT = """
import os, runpy, signal, sys, time, unittest
from pathlib import Path
repo, home, path, case, kind, cap = sys.argv[1:]
sys.dont_write_bytecode = True
sys.path.insert(0, repo)
sys.path.insert(0, str(Path(repo) / 'scripts'))
from tests.data_root_fixture import account
account(unittest.TestCase(), home)
import settings
if case == "legacy":
    settings.LEGACY_ONLY = True
root = Path(home) / '.finolabs/vibecode'
mark = root / 'state/afk-stop' / MARK
limit = root / 'state/quota/limits.json'
opened = []
real_open = os.open

def open_settings(name, *args, **kwargs):
    if name == 'settings.json':
        opened.append(True)
        assert mark.exists() == (kind == 'afk'), 'wrong afk mark order'
        assert not limit.exists(), 'quota mark preceded the settings read'
        if case == 'unreadable':
            raise PermissionError('synthetic unreadable settings file')
        if case == 'swap':
            os.replace(root / 'replacement.json', root / 'settings.json')
    return real_open(name, *args, **kwargs)

alarms = []
real_alarm = signal.alarm
def alarm(seconds):
    alarms.append(seconds)
    return real_alarm(seconds)

signal.alarm = alarm
os.open = open_settings
start = time.monotonic()
try:
    runpy.run_path(path, run_name='__main__')
except SystemExit as done:
    assert done.code == 0, done.code
assert time.monotonic() - start < int(cap), 'hook exceeded its existing time bound'
assert alarms == [int(cap), 0], alarms
assert opened == ([] if case == 'legacy' else [True]), opened
"""


class E2bHookBounds(unittest.TestCase):
    def fixture(self, root, case):
        for relative in ("state/autopilot", "state/quota"):
            folder = root / relative
            folder.mkdir(parents=True, mode=0o700)
            folder.parent.chmod(0o700)
        root.parent.chmod(0o700)
        root.chmod(0o700)
        self.write(root / "host.md", MARKER + HOST_ON)
        start = time.time() - 60
        digest = hashlib.sha256(json.dumps(AFK_LEASE_VALUES, sort_keys=True, separators=(",", ":")).encode())
        self.write(root / "state/autopilot/lease.json",
                   json.dumps({"id": "1" * 32, "start": start, "expiry": start + 3600, "settings_hash": digest.hexdigest(),
                               "repositories": [hashlib.sha256(str(root.parents[1] / "repo").encode()).hexdigest()]}))
        file = root / "settings.json"
        valid = json.dumps({**HEADER, **ON})
        if case == "missing":
            return
        if case == "symlink":
            self.write(root / "target.json", valid)
            file.symlink_to(root / "target.json")
            return
        if case == "legacy":
            valid = json.dumps(HEADER)  # a contradictory, valid file must remain unopened
        elif case == "oversized":
            valid += " " * (256 * 1024)
        elif case == "invalid":
            valid = "{"
        mode = {"0644": 0o644, "0640": 0o640}.get(case, 0o600)
        self.write(file, valid, mode)
        if case == "swap":
            self.write(root / "replacement.json", valid, 0o644)

    def write(self, path, value, mode=0o600):
        path.write_text(value)
        path.chmod(mode)

    def hooks(self, kind, script, cap, payload):
        for case in ("valid", "legacy", "missing", "unreadable", "symlink", "0644", "0640",
                     "swap", "oversized", "invalid"):
            with self.subTest(hook=kind, case=case), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp).resolve() / "home"
                root = home / ".finolabs/vibecode"
                self.fixture(root, case)
                event = payload
                if kind == "afk":
                    checkout = home / "repo"
                    (checkout / ".git").mkdir(parents=True)
                    event = dict(payload, cwd=str(checkout))
                good = case in ("valid", "legacy")
                before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
                if case == "swap":
                    before[Path("settings.json")] = before.pop(Path("replacement.json"))
                boot = f"MARK = {MARK!r}\n" + BOOT
                result = subprocess.run([sys.executable, "-I", "-c", boot, str(ROOT), str(home),
                                         str(ROOT / "scripts" / script), case, kind, str(cap)],
                                        input=json.dumps(event), env={"PATH": os.defpath},
                                        capture_output=True, text=True, timeout=cap + 3)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                limit = root / "state/quota/limits.json"
                mark = root / "state/afk-stop" / MARK
                if kind == "quota":
                    self.assertEqual(result.stdout, "")
                    self.assertFalse(mark.exists())
                    self.assertEqual(limit.exists(), good)
                    if good:
                        value = json.loads(limit.read_text())
                        self.assertEqual(set(value), {"claude"})
                        self.assertRegex(value["claude"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{6})?Z$")
                        self.assertEqual(limit.stat().st_mode & 0o777, 0o600)
                else:
                    self.assertFalse(limit.exists())
                    self.assertTrue(mark.exists())
                    self.assertEqual(mark.stat().st_mode & 0o777, 0o600)
                    self.assertEqual([p.name for p in mark.parent.iterdir()], [MARK])
                    self.assertRegex(mark.read_text(), r"^\d+\.\d{3}$")
                    if good:
                        result = json.loads(result.stdout)
                        self.assertEqual(set(result), {"decision", "reason"})
                        self.assertEqual(result["decision"], "block")
                        self.assertTrue(result["reason"].startswith(AFK_DECISION))
                    else:
                        self.assertEqual(result.stdout, "")
                after = {p.relative_to(root): p.read_bytes() for p in root.rglob("*")
                         if p.is_file() and p not in (limit, mark)}
                self.assertEqual(after, before)

    def test_e2b_quota_hook_preserves_alarm_and_only_marks_when_enabled(self):
        self.hooks("quota", "quota_limit_hook.py", 2, {"error": "rate_limit"})

    def test_e2b_afk_hook_preserves_alarm_and_marks_before_settings_read(self):
        self.hooks("afk", "afk_stop_hook.py", 3, {"hook_event_name": "Stop", "session_id": SESSION})


"""Bounded fail-closed read for E2c-1's auto-merge consumer.

No part 6.3 hook moves in E2c-1. The tests exercise the user-scope read
that can enable a merge, without invoking the merge command or a host hook.
"""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from tests.data_root_fixture import account

SCRIPT = Path(__file__).resolve().parents[1] / "skills/review-gate/scripts/auto_merge.py"


class E2c1AutoMergeRead(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        home = account(self, self.base / "home")
        self.root = home / ".finolabs/vibecode"
        self.root.mkdir(parents=True)
        (self.root / "host.md").write_text(
            "## Machine settings\n\n## Reviews\n- Auto-merge: on (2026-11-30)\n")
        self.file = self.root / "settings.json"
        self.valid = json.dumps({"schema": 1, "converted": "2026-11-30",
                                 "reviews": {"auto_merge": {"value": "on", "date": "2026-11-30"}}}).encode()
        spec = importlib.util.spec_from_file_location("settings_auto_merge", SCRIPT)
        self.am = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.am)

    def write(self, data, mode=0o600):
        self.file.write_bytes(data)
        self.file.chmod(mode)

    def read(self, expected):
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(self.am, "project_value", return_value=None), \
                mock.patch.object(self.am.dr, "read_settings_file", wraps=self.am.dr.read_settings_file) as read, \
                redirect_stdout(stdout), redirect_stderr(stderr):
            start = time.monotonic()
            result = self.am.effective("synthetic/demo", cwd=self.base)
            elapsed = time.monotonic() - start
        self.assertEqual(result, (expected, "user"))
        read.assert_called_once_with(self.am.settings.MAX_BYTES)
        self.assertLess(elapsed, 2, "bounded reader took longer than the fixture's ceiling")
        self.assertEqual(stdout.getvalue() + stderr.getvalue(), "")

    def tree(self):
        return {path.name: (path.lstat().st_mode, path.lstat().st_mtime_ns,
                            os.readlink(path) if path.is_symlink() else path.read_bytes())
                for path in self.root.iterdir()}

    def test_auto_merge_valid_and_error_files_are_bounded_silent_and_read_only(self):
        self.read("off")  # Missing file beside a stale on section.
        for raw, mode, expected in (
                (self.valid, 0o600, "on"),
                (self.valid, 0o644, "off"),
                (self.valid, 0o640, "off"),
                (b"x" * (self.am.settings.MAX_BYTES + 1), 0o600, "off"),
                (b"{", 0o600, "off")):
            with self.subTest(mode=oct(mode), length=len(raw)):
                self.write(raw, mode)
                before = self.tree()
                self.read(expected)
                self.assertEqual(self.tree(), before)
        target = self.root / "target.json"
        target.write_bytes(self.valid)
        target.chmod(0o600)
        self.file.unlink()
        self.file.symlink_to(target)
        before = self.tree()
        self.read("off")
        self.assertEqual(self.tree(), before)

    def test_unreadable_file_keeps_auto_merge_off(self):
        self.write(self.valid)
        before = self.tree()
        real_open = os.open
        attempts = []

        def deny(name, flags, *args, **kwargs):
            if name == "settings.json":
                attempts.append(name)
                raise PermissionError("fixture")
            return real_open(name, flags, *args, **kwargs)

        with mock.patch.object(os, "open", side_effect=deny):
            self.read("off")
        self.assertEqual(attempts, ["settings.json"])
        self.assertEqual(self.tree(), before)

    def test_descriptor_mode_after_path_swap_keeps_auto_merge_off(self):
        self.write(self.valid)
        replacement = self.root / "replacement.json"
        replacement.write_bytes(self.valid)
        replacement.chmod(0o644)
        real_open = os.open
        swaps = []

        def swap_before_open(name, flags, *args, **kwargs):
            if name == "settings.json":
                swaps.append(name)
                os.replace(replacement, self.file)
            return real_open(name, flags, *args, **kwargs)

        with mock.patch.object(os, "open", side_effect=swap_before_open):
            self.read("off")
        self.assertEqual(swaps, ["settings.json"])
        self.assertEqual(self.file.read_bytes(), self.valid)


class E2cSessionViews(E2aRoot):
    def test_session_posting_and_families_ignore_stale_headings_within_bound(self):
        import session_start
        import settings

        self.host(E2A_MARKER + "## Review posting\n- codex: yes (checked 2026-11-30)\n")
        for raw, mode in ((b"{", 0o600), (document(), 0o644), (b" " * (settings.MAX_BYTES + 1), 0o600)):
            self.install(raw, mode)
            before = self.path.stat()
            start = time.monotonic()
            self.assertEqual(session_start.present_families(), session_start.ALL_FAMILIES)
            self.assertIn("codex unverified", session_start.roles_words())
            self.assertLess(time.monotonic() - start, BOUNDS["session_start"])
            self.assertEqual(self.path.stat().st_mtime_ns, before.st_mtime_ns)
