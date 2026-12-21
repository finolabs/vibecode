"""`settings.check` over the schema of docs/specs/settings-file.md parts 4 and 5: one test per class word."""
import copy
import datetime
import json
import os
import pwd
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
import settings  # noqa: E402

TODAY = datetime.date(2026, 12, 8)
DIGEST = "a" * 64


def valid(home):
    import hashlib
    resolved = "/opt/synthetic/claudealt"
    return {
        "schema": 1, "converted": "2026-12-01",
        "delegation": {"mode": "auto", "routing": "off", "auto_gate": "on"},
        "agents": {"coordinator": "claude", "inventory": {"claude": {"present": "yes", "version": "1",
                                                                     "allowed_models": "any", "checked": "x"}}},
        "reach": {"claude": {"codex": "No (blocked)"}},
        "delegate_environment": {"claude": [{"name": "SYNTHETIC_API_TOKEN", "approved": True},
                                            {"name": "PLAIN_NAME", "approved": False}],
                                 "codex": [], "codex_home_row": False},
        "review_posting": {"claude": {"state": "yes", "checked": "2026-12-01"}},
        "reviews": {"rework_limit": 4, "fix_now_cap": 1001, "review_test_modules": 0, "pr_size_limit": 100,
                    "same_family_security_fallback": {"value": "yes", "date": "2026-12-01"},
                    "auto_merge": {"value": "on", "date": "2026-12-08"}},
        "quota_probe": {"enabled": True, "date": "2026-12-01", "changed": "2026-12-01T10:00:00.123456Z",
                        "agents": ["claude", "codex"],
                        "programs": {"claude": {"executable": "/opt/synthetic/claudealt", "resolved": resolved,
                                                "resolved_digest": hashlib.sha256(resolved.encode()).hexdigest()},
                                     "codex": {"executable": "relative/codexalt"}},
                        "claude_configs": [{"label": "default", "folder": "/opt/synthetic/a"},
                                           {"label": "claudealt", "folder": "/opt/synthetic/b"}],
                        "codex_homes": [{"label": "default", "folder": str(home / ".codex")}],
                        "weekly_floors": {"claude/claudealt": 5, "claude/default": 45}},
        "heavy_jobs": {"limits": {"load": 256, "memory_gb": 0, "memory_window_seconds": 1,
                                  "swapout_mb_per_second": 10000, "wait_minutes": 720, "max_minutes": 1.125,
                                  "unit_test_memory_gb": 0.125, "unit_test_ceiling_gb": 4, "light_slots": 6,
                                  "light_load": 0.0001},
                       "gate": {"enabled": True, "commands": [["make", f"test{i}"] for i in range(65)]},
                       "load_guard": {"enabled": True, "limit": None, "minutes": 3}},
        "sandbox": {"enabled": True, "date": "2026-12-01", "srt": {"path": "/opt/synthetic/srt", "version": "1.2.3-beta"},
                    "network": ["api.github.com"], "extra_writable": ["/opt/synthetic/w"], "extra_read_denied": [],
                    "antigravity_desktop": ["/opt/synthetic/node", "/opt/synthetic/desktop.mjs"]},
        "afk": {"hosts": ["Claude Code", "Codex"], "lease_hours": 24, "quota_floor_percent": 0,
                "third_party_instructions": "open", "default_branch": "guard", "excerpts_leave_the_machine": "no",
                "notices": ["strict-removed", "limits-removed"]},
        "agent_snapshot": {"enabled": True}, "project_progress": {"enabled": False},
        "compaction_stop": {"enabled": True, "limit_bytes": 50000},
        "setup_features": {"declined": ["quota", "afk"]},
        "instruction_check": {"enabled": True, "date": "2026-12-01"},
    }


class Schema(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        patcher = mock.patch.object(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(self.home)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.data = valid(self.home)

    def check(self, data):
        return settings.check(json.dumps(data).encode(), None, TODAY)

    def refused(self, word, change):
        data = copy.deepcopy(self.data)
        change(data)
        with self.assertRaises(settings.Refused) as caught:
            self.check(data)
        self.assertEqual(caught.exception.word, word)
        self.assertIn(caught.exception.word, settings.CLASSES)
        return caught.exception

    def test_valid_file_at_every_bound(self):
        self.assertEqual(self.check(self.data)["reviews"]["fix_now_cap"], 1001)
        self.check({"schema": 1, "converted": "2026-12-01"})

    def test_output_cut_protected_servers_are_distinct_names(self):
        names = ["demo-notes", "plugin_example_reference_tools"]
        self.data["output_cut"] = {"enabled": True, "protected_servers": names}
        self.assertEqual(self.check(self.data)["output_cut"]["protected_servers"], names)
        for word, values in (("type", "demo-notes"), ("type", [True]), ("bound", [""]),
                             ("bound", ["demo notes"]), ("bound", ["x" * 65]), ("bound", [names[0]] * 2)):
            with self.subTest(word=word, values=values):
                self.refused(word, lambda data: data["output_cut"].update(protected_servers=values))

    def test_nudge_bands_type_and_bounds(self):
        self.data["compaction_stop"]["nudge_bands"] = [50, 99]
        self.assertEqual(self.check(self.data)["compaction_stop"]["nudge_bands"], [50, 99])
        for word, values in (
            ("bound", [49, 99]), ("bound", [50, 100]), ("bound", [50, 50]), ("bound", [99, 50]),
            ("bound", [50]), ("bound", [50, 85, 99]),
            ("type", "50 99"), ("type", [True, 99]), ("type", [50, 99.0]), ("type", [50, "99"]),
        ):
            with self.subTest(word=word, bands=values):
                self.refused(word, lambda data: data["compaction_stop"].update(nudge_bands=values))

    def test_json(self):
        for raw in (b"{", b"\xff", b'{"schema": NaN}', b"[1,"):
            with self.assertRaises(settings.Refused) as caught:
                settings.check(raw, None, TODAY)
            self.assertEqual(caught.exception.word, "json")

    def test_repeat(self):
        with self.assertRaises(settings.Refused) as caught:
            settings.check(b'{"schema": 1, "converted": "2026-12-01", "reviews": {"rework_limit": 2, "rework_limit": 3}}',
                           None, TODAY)
        self.assertEqual(caught.exception.word, "repeat")

    def test_size(self):
        raw = json.dumps({"schema": 1, "converted": "2026-12-01", "reach": {"claude": {"codex": "x" * 262144}}})
        with self.assertRaises(settings.Refused) as caught:
            settings.check(raw.encode(), None, TODAY)
        self.assertEqual(caught.exception.word, "size")

    def test_unknown_key_closed_objects(self):
        self.refused("unknown-key", lambda d: d.update(extra=1))
        self.refused("unknown-key", lambda d: d["reviews"].update(extra=1))
        self.refused("unknown-key", lambda d: d["heavy_jobs"]["limits"].update(extra=1))
        self.refused("unknown-key", lambda d: d["reviews"]["auto_merge"].update(extra=1))
        self.refused("unknown-key", lambda d: d["agents"]["inventory"].update(stranger={}))

    def test_type(self):
        self.refused("type", lambda d: d["reviews"].update(rework_limit="3"))
        self.refused("type", lambda d: d["reviews"].update(rework_limit=True))
        self.refused("type", lambda d: d["agent_snapshot"].update(enabled="on"))
        self.refused("type", lambda d: d.update(delegation=[]))
        with self.assertRaises(settings.Refused) as caught:
            settings.check(b"[]", None, TODAY)
        self.assertEqual(caught.exception.word, "type")

    def test_bound_at_and_just_outside(self):
        cases = [("reviews", "rework_limit", 1), ("reviews", "rework_limit", 5), ("reviews", "fix_now_cap", -1),
                 ("afk", "lease_hours", 0), ("afk", "lease_hours", 25), ("afk", "quota_floor_percent", 101),
                 ("compaction_stop", "limit_bytes", 49999), ("compaction_stop", "limit_bytes", 20000001),
                 ("delegation", "mode", "sometimes"), ("reviews", "review_test_modules", -1),
                 ("reviews", "review_test_modules", 21), ("reviews", "pr_size_limit", 99)]
        for area, key, value in cases:
            with self.subTest(key=key, value=value):
                self.refused("bound", lambda d: d[area].update({key: value}))
        for key, (low, high) in settings.HEAVY_BOUNDS.items():
            if key == "light_load":  # any positive number, checked below
                continue
            for value in (low - 0.001, high + 0.001):
                with self.subTest(key=key, value=value):
                    self.refused("bound", lambda d: d["heavy_jobs"]["limits"].update({key: value}))
        self.refused("bound", lambda d: d["heavy_jobs"]["limits"].update(load=1.0005))
        for value in (0, -1):
            self.refused("bound", lambda d: d["heavy_jobs"]["limits"].update(light_load=value))
        self.refused("type", lambda d: d["heavy_jobs"]["limits"].update(light_slots=2.5))
        self.refused("type", lambda d: d["reviews"].update(pr_size_limit=1500.5))
        self.refused("bound", lambda d: d["heavy_jobs"]["load_guard"].update(limit=0))
        for value in (4, 96, True, 5.5):
            with self.subTest(reserve=value):
                self.refused("type" if type(value) is not int else "bound",
                             lambda d: d["quota_probe"].update(reserve=value))
        self.refused("bound", lambda d: d["quota_probe"]["weekly_floors"].update({"claude/default": 4}))
        self.refused("bound", lambda d: d["quota_probe"]["weekly_floors"].update({"claude/default": 96}))
        self.refused("bound", lambda d: d["heavy_jobs"]["gate"]["commands"].append([]))
        self.refused("bound", lambda d: d["afk"]["hosts"].append("Codex"))
        self.refused("bound", lambda d: d["sandbox"]["network"].append("not a host"))

    def test_oversized_number_is_a_class_only_bound(self):
        self.refused("bound", lambda d: d["heavy_jobs"]["limits"].update(load=10 ** 400))

    def test_delegate_environment_rules(self):
        env = lambda name, approved: (lambda d: d["delegate_environment"]["claude"].append(  # noqa: E731
            {"name": name, "approved": approved}))
        self.refused("bound", env("SYNTHETIC_SECRET", False))       # sensitive without approval
        self.refused("bound", env("PATH", True))                    # reserved
        self.refused("bound", env("HOME", True))
        self.refused("bound", env("CLAUDE_CONFIG_DIR", True))
        self.refused("bound", env("CODEX_HOME", True))              # reserved
        self.refused("bound", env("FNL_STATE_DIR", True))           # refused by run_env.validate_name
        self.refused("bound", env("LD_PRELOAD", True))
        self.refused("bound", env("lower", True))
        self.refused("bound", env("PLAIN_NAME", False))             # repeated name
        self.refused("bound", lambda d: d["delegate_environment"].update(codex_home_row=True))  # beside `none`

    def test_load_settings_with_listed_account_names(self):
        import delegate_env

        names = ("USER", "LOGNAME", "PLAIN_NAME")
        self.data["delegate_environment"]["codex"] = [{"name": name, "approved": False} for name in names]
        with mock.patch.object(settings.dr, "data_root", return_value=(self.home,)), \
                mock.patch.object(settings.dr, "consent_root", return_value=self.home), \
                mock.patch.object(settings.dr, "read_data", return_value=b"## Machine settings\n"), \
                mock.patch.object(settings.dr, "read_settings_file", return_value=(json.dumps(self.data).encode(), None)):
            snap = settings.load(TODAY, canonical_only=True)
            self.assertEqual(snap.source, "settings")
            self.assertEqual(snap.data, self.data)
            self.assertEqual(settings.delegation_canonical(snap)["auto_gate"], "on")
            self.assertEqual(settings.quota_probe(snap)["claude"]["configs"]["claudealt"], "/opt/synthetic/b")
            with mock.patch.object(settings, "load", return_value=snap):
                source = {name: "synthetic" for name in names}
                self.assertCountEqual(delegate_env.environment("codex", source=source), names)
        self.refused("bound", lambda d: d["delegate_environment"]["codex"].append(
            {"name": "USER", "approved": False}))

    def test_weekly_floor_outside_the_selected_installs(self):
        self.refused("bound", lambda d: d["quota_probe"]["weekly_floors"].update({"codex/missing": 20}))

    def test_date(self):
        self.refused("date", lambda d: d.update(converted="2026-13-01"))
        self.refused("date", lambda d: d["reviews"]["auto_merge"].update(date="2026-12-09"))
        self.refused("date", lambda d: d["review_posting"]["claude"].update(checked="2999-01-01"))
        self.refused("date", lambda d: d["quota_probe"].update(changed="2026-12-01T10:00:00Z"))
        self.refused("date", lambda d: d["sandbox"].update(date="12/01/2026"))

    def test_quota_changed_requires_a_real_utc_timestamp(self):
        self.refused("date", lambda d: d["quota_probe"].update(changed="2026-02-30T10:00:00.000000Z"))

    def test_count(self):
        self.refused("count", lambda d: d["quota_probe"].update(
            claude_configs=[{"label": f"claudealt{i}", "folder": f"/opt/synthetic/{i}"} for i in range(5)]))
        self.refused("count", lambda d: d["sandbox"]["antigravity_desktop"].pop())

    def test_path(self):
        self.refused("path", lambda d: d["sandbox"]["srt"].update(path="srt"))
        self.refused("path", lambda d: d["sandbox"]["extra_writable"].append("relative"))
        self.refused("path", lambda d: d["quota_probe"]["claude_configs"][0].update(folder="relative"))
        self.refused("path", lambda d: d["quota_probe"]["codex_homes"][0].update(folder="/opt/synthetic/codexalt"))

    def test_sandbox_paths_use_legacy_literal_rules(self):
        for key, value in (("extra_writable", ["/synthetic/*"]), ("extra_read_denied", ["/synthetic/../other"]),
                           ("antigravity_desktop", ["/synthetic/bin/node", "/synthetic/bin/other.mjs"])):
            with self.subTest(key=key):
                self.refused("path", lambda d: d["sandbox"].update({key: value}))

    def test_old_program_fields_do_not_affect_quota_configuration(self):
        data = copy.deepcopy(self.data)
        data["quota_probe"]["programs"]["codex"].update(executable="codex", resolved="/old/version")
        self.check(data)

    def test_required(self):
        self.refused("required", lambda d: d.pop("converted"))
        self.refused("required", lambda d: d.pop("schema"))
        self.refused("required", lambda d: d["sandbox"].pop("srt"))
        self.refused("required", lambda d: d["compaction_stop"].pop("limit_bytes"))
        self.refused("required", lambda d: d["quota_probe"].update(agents=[], programs={}, claude_configs=[],
                                                                   codex_homes=[], weekly_floors={}))
        self.refused("required", lambda d: d["reviews"]["auto_merge"].pop("date"))

    def test_unsupported_schema(self):
        with self.assertRaises(settings.Unsupported):
            self.check({"schema": 2, "converted": "2026-12-01"})

    def test_class_words_never_repeat_the_text(self):
        self.refused("type", lambda d: d["reach"]["claude"].update(codex=1))
        error = self.refused("bound", lambda d: d["delegate_environment"]["claude"].append(
            {"name": "SYNTHETIC_SECRET", "approved": False}))
        self.assertNotIn("SYNTHETIC", str(error))


class FileRule(unittest.TestCase):
    """Class `file`, judged on the fstat of the descriptor the bytes came from."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.raw = json.dumps({"schema": 1, "converted": "2026-12-01"}).encode()

    def read(self, name):
        fd = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            return settings.dr.read_file_stat(fd, name, settings.MAX_BYTES)
        finally:
            os.close(fd)

    def write(self, mode, name="settings.json"):
        path = self.folder / name
        path.write_bytes(self.raw)
        os.chmod(path, mode)
        return path

    def test_mode_0600_passes(self):
        self.write(0o600)
        settings.check(*self.read("settings.json"), TODAY)

    def test_group_or_other_bits(self):
        for mode in (0o644, 0o640, 0o604, 0o700):
            with self.subTest(mode=oct(mode)):
                self.write(mode)
                with self.assertRaises(settings.Refused) as caught:
                    settings.check(*self.read("settings.json"), TODAY)
                self.assertEqual(caught.exception.word, "file")

    def test_symlink_is_not_followed(self):
        self.write(0o600, "real.json")
        os.symlink(self.folder / "real.json", self.folder / "settings.json")
        with self.assertRaises(OSError):
            self.read("settings.json")

    def test_not_a_regular_file(self):
        (self.folder / "settings.json").mkdir()
        raw, info = self.read("settings.json")
        with self.assertRaises(settings.Refused) as caught:
            settings.check(raw, info, TODAY)
        self.assertEqual(caught.exception.word, "file")

    def test_foreign_owner(self):
        path = self.write(0o600)
        info = os.stat(path)
        fake = os.stat_result((info.st_mode, info.st_ino, info.st_dev, info.st_nlink, info.st_uid + 1,
                               info.st_gid, info.st_size, 0, 0, 0))
        with self.assertRaises(settings.Refused) as caught:
            settings.check(self.raw, fake, TODAY)
        self.assertEqual(caught.exception.word, "file")

    def test_swapped_after_a_path_check(self):
        path = self.write(0o600)
        os.stat(path)  # a path check that passes
        path.unlink()
        self.write(0o644)  # replaced before the open: only the descriptor's mode can catch it
        with self.assertRaises(settings.Refused) as caught:
            settings.check(*self.read("settings.json"), TODAY)
        self.assertEqual(caught.exception.word, "file")

    def test_oversized(self):
        self.raw = b" " * (settings.MAX_BYTES + 1)
        self.write(0o600)
        raw, info = self.read("settings.json")
        self.assertEqual(len(raw), settings.MAX_BYTES + 1)
        with self.assertRaises(settings.Refused) as caught:
            settings.check(raw, info, TODAY)
        self.assertEqual(caught.exception.word, "size")


if __name__ == "__main__":
    unittest.main()
