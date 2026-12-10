"""E2a source states and reader parity (settings-file.md parts 5, 8.3 and 13)."""
# select-tests: reads tests/settings_e2a_fixture.py tests/fixtures/settings/conversion/heavy_prose.md
import importlib.util
import os
from unittest import mock

from tests.settings_e2a_fixture import (
    E2aRoot, LEGACY_ON, MARKER as E2A_MARKER, OFF as E2A_OFF, ON as E2A_ON, REPO, document, settings, stored_settings,
)

import mode


BAD_DOCUMENTS = {
    "json": b"{",
    "repeat": b'{"schema":1,"schema":1,"converted":"2026-12-01"}',
    "size": b" " * (256 * 1024 + 1),
    "unknown-key": document(extra="synthetic-rejected-text"),
    "type": document(agent_snapshot={"enabled": "yes"}),
    "bound": document(compaction_stop={"nudge_bands": [88, 70]}),
    "date": document(instruction_check={"date": "2026-02-30"}),
    "count": document(quota_probe={"claude_configs": [{}] * 5}),
    "path": document(quota_probe={"agents": ["claude"], "claude_configs": [{"label": "claudealt",
                                                                            "folder": "relative"}]}),
    "required": document(compaction_stop={"enabled": True}),
    "file": document(**E2A_ON),  # Refused on the descriptor's mode, independently of the content.
}


def views(snap):
    return {
        "delegation": settings.delegation(snap),
        "agent_snapshot": (settings.agent_snapshot("dashboard", snap), settings.agent_snapshot("pause", snap)),
        "project_progress": settings.project_progress(snap),
        "compaction_stop": (settings.compaction_stop(snap), settings.nudge_bands(snap)),
        "setup_features": settings.setup_features(snap),
        "instruction_check": settings.instruction_check(snap),
        "heavy_jobs": (settings.heavy_limits(snap)[0]["load"], settings.heavy_gate(snap), settings.load_guard(snap)),
    }


OFF_VIEWS = {
    "delegation": {"delegation_mode": "suggest", "routing": "on", "auto_gate": "off"},
    "agent_snapshot": (False, False),
    "project_progress": None,
    "compaction_stop": (None, (85, 95)),
    "setup_features": [],
    "instruction_check": False,
    "heavy_jobs": (25.0, (False, []), None),
}
ON_VIEWS = {
    "delegation": {"delegation_mode": "auto", "routing": "off", "auto_gate": "on"},
    "agent_snapshot": (True, True),
    "project_progress": {},
    "compaction_stop": (50000, (70, 88)),
    "setup_features": ["quota"],
    "instruction_check": True,
    "heavy_jobs": (30.0, (True, [["synthetic", "work"]]), (42.0, 120.0)),
}


class SettingsStatesE2a(E2aRoot):
    def assert_states(self, snap, state, expected):
        actual = views(snap)
        for area, value in expected.items():
            with self.subTest(area=area, source=state):
                self.assertEqual(snap.state(area), state)
                self.assertEqual(actual[area], value)

    def test_e2a_source_states_and_revocation(self):
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            self.host("# Prose only\n")
            self.assert_states(settings.load(), "none", {**OFF_VIEWS, "project_progress": {}})
            self.host(LEGACY_ON)
            self.assert_states(settings.load(), "legacy", {**ON_VIEWS, "project_progress": {"Project progress": "on"}})
            # Model a converted, then revoked decision without invoking a writer. E4 tests the actual transaction.
            self.host(E2A_MARKER)
            self.install(document(**E2A_ON))
            self.assert_states(settings.load(), "settings", ON_VIEWS)
            self.install(document(**E2A_OFF))
            self.assert_states(settings.load(), "settings", OFF_VIEWS)

            # Restore legacy on sections beside the off decision, then lose either the marker or host.
            for host in (E2A_MARKER + LEGACY_ON, LEGACY_ON, None):
                with self.subTest(host_present=host is not None, marker=bool(host and host.startswith(E2A_MARKER))):
                    if host is None:
                        self.host_path.unlink()
                    else:
                        self.host(host)
                    self.assert_states(settings.load(), "settings", OFF_VIEWS)

            self.host(E2A_MARKER + LEGACY_ON)
            self.path.unlink()
            self.assert_states(settings.load(), "missing", OFF_VIEWS)
            self.install(document())
            self.assert_states(settings.load(), "missing", OFF_VIEWS)
            self.install(document(**dict.fromkeys(E2A_ON, {})))
            self.assert_states(settings.load(), "settings", {**OFF_VIEWS, "project_progress": {}})
            # Remove each area on its own. Other areas still read their settings.
            for area in E2A_ON:
                self.install(document(**{key: value for key, value in E2A_ON.items() if key != area}))
                snap = settings.load()
                self.assert_states(snap, "missing", {area: OFF_VIEWS[area]})
                self.assert_states(snap, "settings", {key: value for key, value in ON_VIEWS.items() if key != area})
            self.install({**document(**E2A_ON), "schema": 2})
            self.assert_states(settings.load(), "unsupported", OFF_VIEWS)
            for word, data in BAD_DOCUMENTS.items():
                with self.subTest(word=word):
                    self.install(data, mode=0o640 if word == "file" else 0o600)
                    snap = settings.load()
                    self.assertEqual(snap.word, word)
                    self.assert_states(snap, "invalid", OFF_VIEWS)
                    self.assertEqual([line for line in settings.show(snap) if line.startswith("settings invalid:")],
                                     ["settings invalid: " + word])
                    self.assertNotIn("synthetic-rejected-text", "\n".join(settings.show(snap)))

    def test_e2a_settings_on_cannot_be_replaced_by_stale_host_off(self):
        stale = (LEGACY_ON.replace("auto\n", "manual\n", 1).replace("\non\n", "\noff\n").replace(": on", ": off")
                 .replace("Enabled: yes", "Enabled: no").replace("Nudge bands: 70 88", "Nudge bands: 85 95")
                 .replace("- quota: declined\n", "").replace("Load limit: 30", "Load limit: 25"))
        self.install(document(**E2A_ON))
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            for host in (E2A_MARKER + stale, stale, None):
                if host is None:
                    self.host_path.unlink()
                else:
                    self.host(host)
                self.assert_states(settings.load(), "settings", ON_VIEWS)

    def test_e2a_legacy_only_getters_never_open_the_data_root_file(self):
        self.host(E2A_MARKER + LEGACY_ON)
        self.install(document(**E2A_OFF))
        with mock.patch.object(settings.dr, "read_settings_file", side_effect=AssertionError("settings file opened")) as read:
            snap = settings.load()
            self.assertTrue(settings.LEGACY_ONLY)
            self.assert_states(snap, "legacy", {**ON_VIEWS, "project_progress": {"Project progress": "on"}})
            read.assert_not_called()

    def test_legacy_heavy_readers_ignore_embedded_prose(self):
        spec = importlib.util.spec_from_file_location("e2a_host_limits", REPO / "skills/checks/scripts/host_limits.py")
        limits = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(limits)
        from heavy_gate_hook import gate_on
        from load_guard_config import configuration

        fixture = REPO / "tests/fixtures/settings/conversion/heavy_prose.md"
        heading_and_limit, paragraph = fixture.read_text().split("\n\n", 1)
        clean = (heading_and_limit + "\n- Heavy-job gate: on\n- Heavy command: synthetic work\n"
                 "- Load guard: on\n- Load guard minutes: 2\n")
        paragraph = "\n" + paragraph
        self.host(clean)
        before = limits.heavy_limits(), gate_on(), configuration()
        self.host(clean + paragraph)
        self.assertEqual((limits.heavy_limits(), gate_on(), configuration()), before)
        self.assertEqual(before[0][0]["load"], 91.0)
        self.assertEqual(before[1:], ((True, [["synthetic", "work"]]), (None, 120.0)))
        self.assertEqual(self.host_path.read_text(), clean + paragraph)

    def test_e2a_delegation_read_override_separate_vs_canonical(self):
        self.host(LEGACY_ON)
        separate = self.home / "external.md"
        separate.write_text("## Delegation mode\nmanual\n## Auto gate\non\n")
        for override in (None, separate, self.host_path):
            with self.subTest(override=override):
                variables = {} if override is None else {"ORCHESTRATION_HOST_CONFIG": str(override)}
                with mock.patch.dict(os.environ, variables, clear=True):
                    self.assertEqual(mode.effective()["delegation_mode"], "manual" if override == separate else "auto")
                    with stored_settings(self.root, delegation={"mode": "suggest", "auto_gate": "off"}):
                        effective = mode.effective()
                        self.assertEqual(effective["delegation_mode"], "manual" if override == separate else "suggest")
                        self.assertEqual(effective["auto_gate"], "off")
                        self.assertEqual(mode.effective(gate_opt_in=True)["delegation_mode"], "suggest")
                self.path.unlink()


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
        snap = settings.load(canonical_only=True)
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
