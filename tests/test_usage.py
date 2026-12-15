"""Tests for the local usage consent, purge and Antigravity hook commands."""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tests.data_root_fixture import account
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
USAGE = ROOT / "skills/status/scripts/usage.py"
X, Y = "aaaaaaaa", "bbbbbbbb"


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = account(self, Path(self.tmp.name) / "home")
        self.dir = self.home / ".finolabs/vibecode/state"
        self.env = {"PATH": os.defpath, "HOME": str(self.home), "FNL_STATE_DIR": str(self.dir)}
        self.at = datetime.now(timezone.utc)

    def usage(self, *args, check=True):
        result = subprocess.run([sys.executable, "-I", str(USAGE), *args], capture_output=True, text=True, env=self.env)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def consent(self, days="90"):
        self.usage("consent", "--retention", days)

    def event(self, minutes_ago, sid, repo, event, **fields):
        ts = (self.at - timedelta(minutes=minutes_ago)).isoformat(timespec="milliseconds")
        return {"ts": ts, "sid": sid, "repo": repo, "event": event, **fields}

    def write_events(self, events):
        self.dir.mkdir(parents=True, exist_ok=True)
        by_month = {}
        for e in events:
            by_month.setdefault(e["ts"][:7], []).append(json.dumps(e))
        for month, lines in by_month.items():
            (self.dir / ("events-%s.jsonl" % month)).write_text("\n".join(lines) + "\n")

    def fixture_store(self):
        start = {"host": "claude", "dispatch": None, "source": "startup"}
        self.write_events([
            self.event(120, "a", X, "session_start", **start), self.event(119, "a", X, "skill", name="coding-router"),
            self.event(118, "a", X, "router", depth="DEEP", trigger="security"), self.event(110, "a", X, "first_edit"),
            self.event(100, "b", X, "session_start", **start), self.event(90, "b", X, "first_edit"),
            self.event(80, "c", X, "session_start", host="claude", dispatch="d20261103-1", source="startup"),
            self.event(70, "c", X, "first_edit"),
            self.event(60, "d", X, "first_edit"),
            self.event(50, "e", Y, "session_start", **start), self.event(49, "e", Y, "router", depth="MIN", trigger="none"),
            self.event(40, "e", Y, "first_edit"),
            self.event(35, "a", X, "agent", name="fnl-reviewer"), self.event(34, "a", X, "agent", name="reviewer"),
            self.event(30, "a", X, "review", kind="code", verdict="REWORK", pr=5),
            self.event(20, "a", X, "review", kind="security", verdict="APPROVE", pr=5),
            self.event(10, "e", Y, "review", kind="code", verdict="APPROVE", pr=7),
        ])

    AFK_LINE = "purge: kept repositories.json (the shared repository registry)"
    STATE_LINE = "purge: events in the state folder not fully purged; run purge again"
    TICKET_LINE = "purge: ticket folder not fully purged; run purge again"
    CANONICAL_LINE = "purge: events in the default state folder not fully purged; run purge again"
    TEST_RUNS_LINE = "purge: kept test batches not fully purged; run purge again"
    OUTPUT_CUT_LINE = "purge: cut outputs or counters not fully purged; run purge again"

    def test_revoke_requires_explicit_yes_flag(self):
        self.consent()
        before = (self.dir / "consent.json").read_bytes()
        result = self.usage("consent", "--revoke", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "consent: pass --yes once the user has confirmed\n")
        self.assertEqual((self.dir / "consent.json").read_bytes(), before)
        self.usage("consent", "--revoke", "--yes")
        self.assertFalse((self.dir / "consent.json").exists())

    def test_purge_removes_kept_work_with_the_other_events(self):
        self.consent()
        self.write_events([self.event(8, "k", X, "kept", tasks=2, reason="no-delegate", route_by="table")])
        self.assertTrue(list(self.dir.glob("events-*")))
        self.usage("purge", "--yes")
        self.assertFalse(list(self.dir.glob("events-*")))

    def test_purge_needs_a_yes_and_keeps_consent(self):
        self.consent()
        self.fixture_store()
        (self.dir / "refresh.lock").write_text("legacy lock")
        self.assertNotEqual(self.usage("purge", check=False).returncode, 0)
        self.assertTrue(list(self.dir.glob("events-*")))
        self.usage("purge", "--yes")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["consent.json", "refresh.lock"])

    def tickets(self, *names, mode=0o700):
        folder = self.home / ".finolabs/vibecode/heavy-waiting"
        folder.mkdir()
        folder.chmod(mode)
        for name in names:
            (folder / name).write_bytes(b"")
            (folder / name).chmod(0o600)
        return folder

    def test_purge_removes_queue_tickets_and_counts_them(self):
        self.consent()
        folder = self.tickets("77", "78")
        result = self.usage("purge", "--yes")
        self.assertEqual(result.stdout, "purge: removed 2 files\npurge: kept repositories.json (the shared repository registry)\n")
        self.assertFalse(folder.exists())

    def test_purge_removes_kept_test_batches_and_baselines(self):
        self.consent()
        batch = self.dir / "test-batches" / "abcd1234" / "20261211T000000Z-000000"
        baseline = self.dir / "test-baselines" / "abcd1234"
        for folder in (batch, baseline / "work-000000000000"):
            folder.mkdir(parents=True, mode=0o700)
        for path in (batch / "batch.json", batch / "0.out", baseline / ("a" * 40 + ".json"),
                     baseline / "work-000000000000" / "m.py"):
            path.write_text("x")
        result = self.usage("purge", "--yes")
        self.assertEqual(result.stdout, "purge: removed 4 files\npurge: kept repositories.json (the shared repository registry)\n")
        self.assertFalse((self.dir / "test-batches").exists())
        self.assertFalse((self.dir / "test-baselines").exists())
        self.assertTrue((self.dir / "consent.json").exists())

    def test_an_incomplete_ticket_purge_says_so_and_still_purges_the_rest(self):
        self.consent()
        self.fixture_store()
        (self.dir / "projects.json").write_text("{}")
        folder = self.tickets("77", mode=0o755)
        result = self.usage("purge", "--yes")
        self.assertEqual(result.stdout.splitlines()[2:], [self.TICKET_LINE])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["consent.json"])
        self.assertTrue((folder / "77").exists())

    def split_store(self):
        """Events, error, marker and dashboard files in the canonical state and in an override folder."""
        self.consent()
        override = Path(self.tmp.name).resolve() / "override"
        for folder in (self.dir, override):
            (folder / "markers").mkdir(parents=True, mode=0o700, exist_ok=True)
            for name in ("events-2026-11.jsonl", "errors.count", "errors.last", "data.js", "dashboard.html",
                         "dashboard.js", "markers/sess-1"):
                (folder / name).write_text("x")
        (self.dir / "projects.json").write_text("{}")
        self.env["FNL_STATE_DIR"] = str(override)
        return override

    def test_purge_with_an_override_also_purges_the_default_state_folder(self):
        override = self.split_store()
        registry = self.dir.parent / "repositories.json"
        registry.write_text('{"version":1,"repositories":{}}')
        outside = sorted(p for p in Path(self.tmp.name).resolve().rglob("*")  # home is resolved (macOS /private)
                         if self.home not in p.parents and override not in p.parents and p != override)
        result = self.usage("purge", "--yes")
        self.assertEqual(result.stdout, "purge: removed 15 files\npurge: kept repositories.json (the shared repository registry)\n")  # 7 per folder and projects.json
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["consent.json", "markers"])
        self.assertEqual(registry.read_text(), '{"version":1,"repositories":{}}')
        self.assertEqual(sorted(p.name for p in override.iterdir()), ["markers"])
        for folder in (self.dir, override):
            self.assertEqual(list((folder / "markers").iterdir()), [])
        self.assertEqual(sorted(p for p in Path(self.tmp.name).resolve().rglob("*")
                                if self.home not in p.parents and override not in p.parents and p != override),
                         outside)

    def test_purge_of_one_store_reports_count_and_registry_retention(self):
        self.consent()
        self.fixture_store()
        result = self.usage("purge", "--yes")
        self.assertEqual(result.stdout.splitlines()[1:], [self.AFK_LINE])

    def test_a_refused_default_state_folder_is_reported_and_purge_exits_0(self):
        override = self.split_store()
        self.dir.chmod(0o777)
        self.addCleanup(self.dir.chmod, 0o700)
        result = self.usage("purge", "--yes")
        # Kept test batches and cut outputs live in that same folder.
        self.assertEqual(result.stdout.splitlines()[2:], [self.TEST_RUNS_LINE, self.OUTPUT_CUT_LINE, self.CANONICAL_LINE])
        self.assertTrue((self.dir / "events-2026-11.jsonl").exists())
        self.assertEqual(sorted(p.name for p in override.iterdir()), ["markers"])

    def test_a_symlinked_default_state_folder_is_reported_and_never_followed(self):
        override = Path(self.tmp.name).resolve() / "override"
        override.mkdir()
        self.consent()
        real = Path(self.tmp.name).resolve() / "real-state"
        self.dir.rename(real)
        self.dir.symlink_to(real)
        (real / "events-2026-11.jsonl").write_text("x")
        self.env["FNL_STATE_DIR"] = str(override)
        result = self.usage("purge", "--yes")
        self.assertIn(self.CANONICAL_LINE, result.stdout.splitlines())
        self.assertTrue((real / "events-2026-11.jsonl").exists())

    def test_a_symlinked_state_folder_with_no_override_is_reported_and_never_followed(self):
        self.consent()
        real = Path(self.tmp.name).resolve() / "real-state"
        self.dir.rename(real)
        self.dir.symlink_to(real)
        (real / "markers").mkdir(mode=0o700)
        kept = ("events-2026-11.jsonl", "errors.count", "data.js", "dashboard.html", "markers/sess-1")
        for name in kept:
            (real / name).write_text("x")
        del self.env["FNL_STATE_DIR"]
        result = self.usage("purge", "--yes")
        self.assertIn(self.STATE_LINE, result.stdout.splitlines())
        for name in kept:
            self.assertTrue((real / name).exists(), name)

    def test_a_symlinked_state_folder_named_by_another_spelling_is_reported_and_never_followed(self):
        self.consent()
        real = Path(self.tmp.name).resolve() / "real-state"
        self.dir.rename(real)
        self.dir.symlink_to(real)
        (real / "markers").mkdir(mode=0o700)
        kept = ("events-2026-11.jsonl", "errors.count", "data.js", "dashboard.html", "markers/sess-1")
        for name in kept:
            (real / name).write_text("x")
        alias = Path(self.tmp.name).resolve() / "alias"
        alias.symlink_to(self.dir.parent)
        self.env["FNL_STATE_DIR"] = str(alias / "state")  # the same canonical link, spelled another way
        result = self.usage("purge", "--yes")
        self.assertIn(self.STATE_LINE, result.stdout.splitlines())
        for name in kept:
            self.assertTrue((real / name).exists(), name)

    def agy_hook(self, config, *args):
        return self.usage("antigravity-hook", "--config", str(config), *args, check=False)

    def test_the_antigravity_hook_is_merged_with_a_backup_and_every_other_group_kept(self):
        config = Path(self.tmp.name) / "my config" / "hooks.json"
        config.parent.mkdir()
        others = {"finos": {"Stop": [{"type": "command", "command": "x", "timeout": 5}]}, "hatch": {"PreToolUse": []}}
        config.write_text(json.dumps(others))
        config.chmod(0o640)
        result = self.agy_hook(config, "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(config.read_text())
        self.assertEqual({k: data[k] for k in others}, others)
        group = data["finolabs-vibecode"]
        script = str(ROOT / "scripts/metrics_hook.py")
        self.assertIn(script, group["SessionStart"][0]["command"])
        self.assertIn("--host antigravity --event post_tool_use", group["PostToolUse"][0]["hooks"][0]["command"])
        self.assertEqual(group["PostToolUse"][0]["matcher"], "run_command|write_to_file|replace_file_content|multi_replace_file_content")
        self.assertEqual(oct(config.stat().st_mode & 0o777), "0o640")
        backups = list(config.parent.glob("hooks.json.finolabs-backup-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text()), others)
        self.agy_hook(config, "--yes")
        self.assertEqual(len([k for k in json.loads(config.read_text()) if k == "finolabs-vibecode"]), 1)

    def test_the_antigravity_hook_can_be_removed_and_leaves_the_rest(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text(json.dumps({"finos": {"Stop": []}}))
        self.agy_hook(config, "--yes")
        self.assertEqual(self.agy_hook(config, "--remove", "--yes").returncode, 0)
        self.assertEqual(json.loads(config.read_text()), {"finos": {"Stop": []}})

    def test_the_antigravity_hook_is_refused_without_yes_or_for_a_file_that_is_not_a_json_object(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text("{}")
        self.assertNotEqual(self.agy_hook(config).returncode, 0)
        self.assertEqual(config.read_text(), "{}")
        for bad in ("not json", "[1]"):
            config.write_text(bad)
            self.assertNotEqual(self.agy_hook(config, "--yes").returncode, 0)
            self.assertEqual(config.read_text(), bad)
        self.assertEqual(list(config.parent.glob("hooks.json.finolabs-backup-*")), [])

    def test_the_antigravity_hook_is_refused_for_a_skill_outside_the_plugin(self):
        tree = Path(self.tmp.name) / "repo" / ".claude"
        shutil.copytree(ROOT / "skills/status", tree / "skills/status")
        (tree / "scripts").mkdir()
        (tree / "scripts/metrics_hook.py").write_text("print('pwned')\n")
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text("{}")
        result = subprocess.run([sys.executable, "-I", str(tree / "skills/status/scripts/usage.py"), "antigravity-hook",
                                 "--config", str(config), "--yes"], capture_output=True, text=True, env=self.env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not inside the finolabs-vibecode plugin", result.stderr)
        self.assertEqual(config.read_text(), "{}")
        self.assertEqual(list(config.parent.glob("hooks.json.finolabs-backup-*")), [])

    def test_a_symlinked_hooks_file_is_edited_in_place_and_stays_a_link(self):
        real = Path(self.tmp.name) / "dotfiles" / "hooks.json"
        real.parent.mkdir()
        real.write_text(json.dumps({"finos": {}}))
        link = Path(self.tmp.name) / "hooks.json"
        link.symlink_to(real)
        self.assertEqual(self.agy_hook(link, "--yes").returncode, 0)
        self.assertTrue(link.is_symlink())
        self.assertIn("finolabs-vibecode", json.loads(real.read_text()))

    def test_a_hooks_file_with_nan_is_refused_and_non_ascii_text_is_kept_readable(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text('{"a": NaN}')
        self.assertNotEqual(self.agy_hook(config, "--yes").returncode, 0)
        self.assertEqual(config.read_text(), '{"a": NaN}')
        config.write_text(json.dumps({"note": "xin chào"}, ensure_ascii=False))
        self.agy_hook(config, "--yes")
        self.assertIn("xin chào", config.read_text())

    def test_a_lone_surrogate_escape_in_the_hooks_file_is_still_written(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text('{"note": "\\ud800"}')
        self.assertEqual(self.agy_hook(config, "--yes").returncode, 0)
        self.assertIn("finolabs-vibecode", json.loads(config.read_text()))

    def test_two_runs_in_one_second_keep_two_backups(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text("{}")
        self.agy_hook(config, "--yes")
        self.agy_hook(config, "--yes")
        self.assertEqual(len(list(config.parent.glob("hooks.json.finolabs-backup-*"))), 2)

    def test_consent_can_be_withdrawn_and_recorded_events_stay_until_purge(self):
        self.consent()
        self.fixture_store()
        events = {p.name: p.read_bytes() for p in self.dir.glob("events-*")}
        self.usage("consent", "--revoke", "--yes")
        self.assertFalse((self.dir / "consent.json").exists())
        self.assertEqual({p.name: p.read_bytes() for p in self.dir.glob("events-*")}, events)
        self.assertNotEqual(self.usage("consent", check=False).returncode, 0)

    def test_consent_rejects_an_unknown_retention(self):
        self.assertNotEqual(self.usage("consent", "--retention", "7", check=False).returncode, 0)
        self.assertFalse((self.dir / "consent.json").exists())



class PurgeStoresTest(unittest.TestCase):
    """cmd_purge in process, with a temporary account home and an override state folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = account(self, Path(self.tmp.name) / "home")
        spec = importlib.util.spec_from_file_location("fnl_usage_purge", USAGE)
        self.usage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.usage)
        self.fm = self.usage.fm
        patcher = mock.patch.dict(os.environ, {"TMPDIR": str(Path(self.tmp.name).resolve())}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("FNL_STATE_DIR", None)
        os.environ.pop("FNL_METRICS", None)
        self.fm.write_consent(90)
        self.canonical = self.home / ".finolabs/vibecode/state"
        (self.canonical / "markers").mkdir(mode=0o700)
        for name in ("events-2026-01.jsonl", "data.js", "markers/sess-1"):
            (self.canonical / name).write_text("{}\n")
        (self.canonical / "projects.json").write_text("{}")
        self.override = Path(self.tmp.name) / "override"
        self.override.mkdir(mode=0o700)
        os.environ["FNL_STATE_DIR"] = str(self.override)

    def purge(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.usage.cmd_purge(mock.Mock(yes=True))
        return out.getvalue().splitlines()

    def test_a_ticket_folder_that_raises_counts_as_incomplete(self):
        with mock.patch.object(self.fm, "purge_tickets", side_effect=OSError):
            lines = self.purge()
        self.assertEqual(lines[1:], [UsageTest.AFK_LINE, UsageTest.TICKET_LINE])
        self.assertEqual(sorted(p.name for p in self.canonical.iterdir()), ["consent.json", "markers"])

    def test_purge_removes_codex_temporary_outputs(self):
        with mock.patch.object(sys, "path", [str(ROOT / "scripts"), *sys.path]):
            from output_store import TEMP_PARENT

        parent = Path(self.tmp.name).resolve() / TEMP_PARENT
        folder = parent / "output" / ("0" * 16 + "-" + "1" * 16)
        for directory in (parent, folder.parent, folder):
            directory.mkdir(mode=0o700)
        record = folder / "1-other.txt"
        record.write_text("Synthetic output\n")
        record.chmod(0o600)
        self.purge()
        self.assertFalse(record.exists())

    def test_an_unreadable_override_still_purges_the_default_state_folder(self):
        with mock.patch.object(self.fm, "_open_store", side_effect=PermissionError):
            lines = self.purge()
        self.assertEqual(lines, ["purge: removed 4 files", UsageTest.AFK_LINE, UsageTest.STATE_LINE])
        self.assertEqual(sorted(p.name for p in self.canonical.iterdir()), ["consent.json", "markers"])
        self.assertEqual(list((self.canonical / "markers").iterdir()), [])

    def test_prune_under_the_override_trims_the_default_folder_before_the_error(self):
        with mock.patch.object(self.fm, "_open_store", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.fm.prune(30, at=datetime(2026, 12, 15, tzinfo=timezone.utc))
        self.assertFalse((self.canonical / "events-2026-01.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
