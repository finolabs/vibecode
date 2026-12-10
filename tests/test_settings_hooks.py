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
settings._TEST_JSON_PATH = case != 'legacy'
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
                   json.dumps({"id": "1" * 32, "start": start, "expiry": start + 3600, "settings_hash": digest.hexdigest()}))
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
                good = case in ("valid", "legacy")
                before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
                if case == "swap":
                    before[Path("settings.json")] = before.pop(Path("replacement.json"))
                boot = f"MARK = {MARK!r}\n" + BOOT
                result = subprocess.run([sys.executable, "-I", "-c", boot, str(ROOT), str(home),
                                         str(ROOT / "scripts" / script), case, kind, str(cap)],
                                        input=json.dumps(payload), env={"PATH": os.defpath},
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
