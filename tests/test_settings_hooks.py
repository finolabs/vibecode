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
                mock.patch.object(self.am.settings, "_TEST_JSON_PATH", True), \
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
