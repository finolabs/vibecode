"""E2c-1 reader states (settings-file.md parts 5 and 8.3 item 4)."""
import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import review_limits
import settings

DATE = "2026-11-30"
REVIEWS = "## Reviews\n- Rework limit: 3\n- Fix-now cap: 2\n- Auto-merge: on (2026-11-30)\n"
AGENTS = ("## Agents on this machine\n"
          "| Codex | yes | 1.0 | custom-model | 2026-11-30 |\n")
MARKER = "## Machine settings\n"


class E2c1States(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = account(self, Path(tmp.name))
        self.root = home / ".finolabs/vibecode"
        self.root.mkdir(parents=True)
        self.host = self.root / "host.md"
        self.file = self.root / "settings.json"
        patcher = mock.patch.object(settings, "_TEST_JSON_PATH", True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stored, self.converted = settings.build_conversion(
            (REVIEWS + "\n" + AGENTS).encode(), datetime.date.fromisoformat(DATE))

    def write(self, doc):
        self.write_raw(json.dumps(doc).encode())

    def write_raw(self, raw, mode=0o600):
        self.file.write_bytes(raw)
        self.file.chmod(mode)

    def assert_readings(self, state, *, enabled=False, limits=(4, 5), model=None, word=None):
        snap = settings.load(read_override=False)
        for area in ("reviews", "agents"):
            self.assertEqual(snap.state(area), state)
        self.assertEqual(snap.word, word)
        self.assertEqual(settings.auto_merge(snap), enabled)
        self.assertEqual((review_limits.rework_limit(), review_limits.fix_now_cap()), limits)
        rows = settings.agents(snap, inventory=True)
        self.assertEqual(rows.get("codex", {}).get("allowed_models"), model)
        if word is not None:
            self.assertIn("reviews source=invalid class=" + word, settings.show(snap))
            self.assertIn("agents source=invalid class=" + word, settings.show(snap))
            self.assertIn("settings invalid: " + word, settings.show(snap))

    def test_legacy_none_settings_missing_and_unsupported(self):
        self.host.write_text("# Host prose\n")
        self.assert_readings("none")
        self.host.write_text(REVIEWS + "\n" + AGENTS)
        self.assert_readings("legacy", enabled=True, limits=(3, 2), model="custom-model")
        self.host.write_bytes(self.converted)
        self.write_raw(self.stored)
        self.assert_readings("settings", enabled=True, limits=(3, 2), model="custom-model")
        self.file.unlink()
        self.assert_readings("missing")
        self.write({"schema": 1, "converted": DATE})
        self.assert_readings("missing")
        self.write({"schema": 2, "converted": DATE})
        self.assert_readings("unsupported")

    def test_revoked_auto_merge_stays_off_when_legacy_sections_return_or_marker_is_lost(self):
        self.host.write_bytes(self.converted)
        self.write_raw(self.stored)
        self.assert_readings("settings", enabled=True, limits=(3, 2), model="custom-model")
        for enabled in (True, False):
            doc = json.loads(self.stored)
            doc["reviews"]["auto_merge"]["value"] = "on" if enabled else "off"
            self.write(doc)  # The actual on/off writer lands in E4.
            for stale in (REVIEWS, REVIEWS.replace("on (", "off (")):
                for prefix in (self.converted, b""):
                    with self.subTest(enabled=enabled, marker=bool(prefix), stale_on="on (" in stale):
                        self.host.write_bytes(prefix + b"\n" + stale.encode())
                        self.assert_readings("settings", enabled=enabled, limits=(3, 2), model="custom-model")
            self.host.unlink()
            self.assert_readings("settings", enabled=enabled, limits=(3, 2), model="custom-model")
        self.host.write_text(MARKER + "\n" + REVIEWS + "\n" + AGENTS)
        self.file.unlink()
        self.assert_readings("missing")
        self.write({"schema": 1, "converted": DATE})
        self.assert_readings("missing")
        self.write({"schema": 2, "converted": DATE})
        self.assert_readings("unsupported")

    def test_every_invalid_class_refuses_both_areas_beside_stale_on(self):
        self.host.write_text(MARKER + "\n" + REVIEWS + "\n" + AGENTS)
        off = json.loads(self.stored)
        off["reviews"]["auto_merge"]["value"] = "off"
        self.write(off)
        self.assert_readings("settings", limits=(3, 2), model="custom-model")
        cases = (
            ("json", b"{", 0o600),
            ("repeat", self.stored.replace(b'"schema": 1,', b'"schema": 1, "schema": 1,'), 0o600),
            ("size", b" " * (settings.MAX_BYTES + 1), 0o600),
            ("unknown-key", dict(off, unexpected=True), 0o600),
            ("type", dict(off, reviews=[]), 0o600),
            ("bound", dict(off, reviews={"rework_limit": 5}), 0o600),
            ("date", dict(off, converted="2026-02-30"), 0o600),
            ("count", dict(off, quota_probe={"claude_configs": [{}] * 5}), 0o600),
            ("path", dict(off, sandbox={"extra_writable": ["relative"]}), 0o600),
            ("required", dict(off, reviews={"auto_merge": {"value": "off"}}), 0o600),
            ("file", off, 0o644),
        )
        for word, data, mode in cases:
            with self.subTest(word=word):
                raw = data if isinstance(data, bytes) else json.dumps(data).encode()
                self.write_raw(raw, mode)
                self.assert_readings("invalid", word=word)

    def test_legacy_only_does_not_open_settings_and_keeps_legacy_views(self):
        self.host.write_text(MARKER + "\n" + REVIEWS + "\n" + AGENTS)
        self.write({"schema": 1, "converted": DATE, "reviews": {"auto_merge": {"value": "off", "date": DATE}},
                    "agents": {}})
        with mock.patch.object(settings, "_TEST_JSON_PATH", False), \
                mock.patch.object(settings.dr, "read_settings_file", side_effect=AssertionError("settings opened")):
            self.assertTrue(settings.LEGACY_ONLY)
            self.assert_readings("legacy", enabled=True, limits=(3, 2), model="custom-model")
