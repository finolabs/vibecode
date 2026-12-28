"""Session title requests and prompt hooks use a synthetic data root."""
import hashlib
import json
import os
import shutil
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/tidy/scripts/session_title.py"
HOOK = ROOT / "scripts/session_title_hook.py"
SESSION = "4f3bdb7c-8000-4321-8b07-57289894be67"
TITLE = "👩🏽‍💻 Fix café tests"
WORKER = {"FNL_RUN_ROLE": "worker", "FNL_DISPATCH_ID": "d20261227-235829-abcd"}


class SessionTitleHookTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = account(self, Path(temporary.name) / "home")
        self.root = self.home / ".finolabs/vibecode"
        self.folder = self.root / "state/session-titles"
        self.request = self.folder / hashlib.sha256(SESSION.encode()).hexdigest()

    def run_script(self, path, *args, raw=b"", switches=None):
        return subprocess.run([sys.executable, "-I", str(path), *args], input=raw,
                              capture_output=True, timeout=5,
                              env={"HOME": str(self.home), **(switches or {})})

    def set_title(self, session=SESSION, title=TITLE, switches=None):
        return self.run_script(SCRIPT, "set", "--session", session, "--title", title, switches=switches)

    def prompt(self, session=SESSION, raw=None, switches=None, **fields):
        if raw is None:
            raw = json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": session, **fields}).encode()
        return self.run_script(HOOK, raw=raw, switches=switches)

    def assert_quiet(self, result):
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))

    def queue(self, title=TITLE):
        result = self.set_title(title=title)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertIn(b"next prompt", result.stdout)

    def test_standalone_skill_reports_missing_hook(self):
        skill = self.home / "skills/tidy"
        shutil.copytree(ROOT / "skills/tidy", skill)
        result = self.run_script(skill / "scripts/session_title.py", "set", "--session", SESSION, "--title", TITLE)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(result.stderr, b"The title hook is not installed here; use /rename <title>.\n")

    def test_standalone_skill_does_not_import_repository_scripts(self):
        scripts = self.home / "scripts"
        scripts.mkdir()
        marker = self.home / "imported"
        (scripts / "run_env.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
            "def refuse_in_worker_mode():\n    pass\n"
        )
        manifest = self.home / ".claude-plugin/plugin.json"
        manifest.parent.mkdir()
        script = self.home / "skills/tidy/scripts/session_title.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(SCRIPT, script)
        for content in (None, b'{"name": "other-plugin"}', b"[]", b"invalid JSON", b"\xff"):
            with self.subTest(manifest=content):
                if content is not None:
                    manifest.write_bytes(content)
                result = self.run_script(script, "set", "--session", SESSION, "--title", TITLE)
                self.assertFalse(marker.exists())
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (2, b"", b"The title hook is not installed here; use /rename <title>.\n"))
        manifest.unlink()
        valid = self.home / "valid-manifest.json"
        valid.write_text('{"name": "finolabs-vibecode"}')
        manifest.symlink_to(valid)
        result = self.run_script(script, "set", "--session", SESSION, "--title", TITLE)
        self.assertFalse(marker.exists())
        self.assertEqual(result.returncode, 2)

        manifest.unlink()
        shutil.copyfile(valid, manifest)
        (self.home / "skills").rename(self.home / "standalone")
        result = self.run_script(self.home / "standalone/tidy/scripts/session_title.py",
                                 "set", "--session", SESSION, "--title", TITLE)
        self.assertFalse(marker.exists())
        self.assertEqual(result.returncode, 2)

    def test_request_is_private_and_consumed_once(self):
        self.queue()
        self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.request.stat().st_mode), 0o600)
        result = self.prompt(session_title="A title the user set")
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(json.loads(result.stdout), {"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "sessionTitle": TITLE,
        }})
        self.assertFalse(self.request.exists())
        self.assert_quiet(self.prompt())

    def test_other_session_leaves_pending_request_and_a_new_request_replaces_it(self):
        self.queue()
        self.assert_quiet(self.prompt(session="another_session-123"))
        self.assertEqual(json.loads(self.request.read_text())[1], TITLE)
        self.queue("New title")
        self.assertEqual(list(self.folder.iterdir()), [self.request])
        self.assertEqual(json.loads(self.prompt().stdout)["hookSpecificOutput"]["sessionTitle"], "New title")

    def test_invalid_requests_are_deleted_without_output(self):
        self.queue()
        old = time.time() - 86401
        os.utime(self.request, (old, old))
        self.assert_quiet(self.prompt())
        self.assertFalse(self.request.exists())
        for body in (b"", b"x" * 513, b"\xff", b"{}", json.dumps([old, TITLE]).encode(),
                     json.dumps([int(time.time() - 86401), TITLE]).encode(),
                     json.dumps([int(time.time()), "bad\u200btitle"]).encode()):
            with self.subTest(body=body[:20]):
                self.request.write_bytes(body)
                self.request.chmod(0o600)
                self.assert_quiet(self.prompt())
                self.assertFalse(self.request.exists())
        self.queue()
        self.request.chmod(0o644)
        self.assert_quiet(self.prompt())
        self.assertFalse(self.request.exists())

    def test_links_are_removed_and_the_target_is_left_alone(self):
        self.queue()
        target = self.home / "target"
        self.request.rename(target)
        for make_link in (self.request.symlink_to, lambda path: os.link(path, self.request)):
            make_link(target)
            self.assert_quiet(self.prompt())
            self.assertFalse(os.path.lexists(self.request))
            self.assertEqual(json.loads(target.read_text())[1], TITLE)

    def test_foreign_file_is_rejected_without_reading_it(self):
        self.queue()
        boot = """
import os, runpy, sys
from types import SimpleNamespace
original_open = os.open
original_stat = os.stat
name = sys.argv[2]
def stat(path, *args, **kwargs):
    info = original_stat(path, *args, **kwargs)
    if path == name:
        return SimpleNamespace(st_mode=info.st_mode, st_uid=os.getuid() + 1)
    return info
def open(path, *args, **kwargs):
    if path == name:
        raise SystemExit(91)
    return original_open(path, *args, **kwargs)
os.stat = stat
os.open = open
runpy.run_path(sys.argv[1], run_name="__main__")
"""
        # Run the same synthetic account bootstrap before simulating foreign ownership.
        probe = self.home / "foreign.py"
        probe.write_text(boot)
        result = self.run_script(probe, str(HOOK), self.request.name,
                                 raw=json.dumps({"session_id": SESSION}).encode())
        self.assert_quiet(result)
        self.assertFalse(self.request.exists())

    def test_switch_worker_and_broken_input_fail_open(self):
        self.queue()
        for switches in ({"FNL_SESSION_TITLE": "off"}, WORKER):
            self.assert_quiet(self.prompt(switches=switches))
            self.assertTrue(self.request.exists())
        for raw in (b"", b"{", b"[]", b'{"session_id": 123}', b"x" * (64 * 1024)):
            self.assert_quiet(self.prompt(raw=raw))
            self.assertTrue(self.request.exists())
        self.assert_quiet(self.prompt(session="../outside"))
        self.assertTrue(self.request.exists())

    def test_request_refuses_bad_input_and_disabled_or_worker_mode(self):
        for session in ("", ".", "../a", "/a", "a/b", "a\\b", "a b", "a" * 129):
            with self.subTest(session=session):
                self.assertNotEqual(self.set_title(session=session).returncode, 0)
        for title in ("", "x" * 81, "two\nlines", "tab\t", "bell\x07", "bidi\u202e",
                      "zero\u200bwidth", "zero\u200cwidth", "word\u200djoin",
                      "👩\u200d", "👩\u200da", "invisible\u034f", "invisible\u3164"):
            with self.subTest(title=title):
                self.assertNotEqual(self.set_title(title=title).returncode, 0)
        self.assertNotEqual(self.set_title(switches={"FNL_SESSION_TITLE": "off"}).returncode, 0)
        self.assertEqual(self.set_title(switches=WORKER).returncode, 125)
        self.assertFalse(self.root.exists())

    def test_prompt_and_transcript_are_never_used_or_stored(self):
        self.queue()
        transcript = self.home / "TRANSCRIPT_PATH"
        # Opening this FIFO for a blocking read would time out.
        os.mkfifo(transcript)
        fields = {"prompt": "PROMPT_SENTINEL", "transcript_path": str(transcript)}
        self.assert_quiet(self.prompt(session="other-session", **fields))
        files = [path for path in self.root.rglob("*") if path.is_file()]
        self.assertEqual(files, [self.request])
        self.assertEqual(json.loads(self.request.read_text())[1], TITLE)
        result = self.prompt(**fields)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["sessionTitle"], TITLE)
        self.assertNotIn(b"PROMPT_SENTINEL", result.stdout)
        self.assertNotIn(b"TRANSCRIPT_PATH", result.stdout)
        self.assertFalse(any(path.is_file() for path in self.root.rglob("*")))


if __name__ == "__main__":
    unittest.main()
