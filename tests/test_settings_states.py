"""E2a source states and reader parity (settings-file.md parts 5, 8.3 and 13)."""
# select-tests: reads tests/settings_e2a_fixture.py tests/fixtures/settings/conversion/heavy_prose.md
import importlib.util
import os
from unittest import mock

from tests.settings_e2a_fixture import (
    E2aRoot, LEGACY_ON, MARKER, OFF, ON, REPO, document, settings, stored_settings,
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
    "file": document(**ON),  # Refused on the descriptor's mode, independently of the content.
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
            self.host(MARKER)
            self.install(document(**ON))
            self.assert_states(settings.load(), "settings", ON_VIEWS)
            self.install(document(**OFF))
            self.assert_states(settings.load(), "settings", OFF_VIEWS)

            # Restore legacy on sections beside the off decision, then lose either the marker or host.
            for host in (MARKER + LEGACY_ON, LEGACY_ON, None):
                with self.subTest(host_present=host is not None, marker=bool(host and host.startswith(MARKER))):
                    if host is None:
                        self.host_path.unlink()
                    else:
                        self.host(host)
                    self.assert_states(settings.load(), "settings", OFF_VIEWS)

            self.host(MARKER + LEGACY_ON)
            self.path.unlink()
            self.assert_states(settings.load(), "missing", OFF_VIEWS)
            self.install(document())
            self.assert_states(settings.load(), "missing", OFF_VIEWS)
            self.install(document(**dict.fromkeys(ON, {})))
            self.assert_states(settings.load(), "settings", {**OFF_VIEWS, "project_progress": {}})
            # Remove each area on its own. Other areas still read their settings.
            for area in ON:
                self.install(document(**{key: value for key, value in ON.items() if key != area}))
                snap = settings.load()
                self.assert_states(snap, "missing", {area: OFF_VIEWS[area]})
                self.assert_states(snap, "settings", {key: value for key, value in ON_VIEWS.items() if key != area})
            self.install({**document(**ON), "schema": 2})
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
        self.install(document(**ON))
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            for host in (MARKER + stale, stale, None):
                if host is None:
                    self.host_path.unlink()
                else:
                    self.host(host)
                self.assert_states(settings.load(), "settings", ON_VIEWS)

    def test_e2a_legacy_only_getters_never_open_the_data_root_file(self):
        self.host(MARKER + LEGACY_ON)
        self.install(document(**OFF))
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
