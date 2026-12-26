"""E2a source states and reader parity (settings-file.md parts 5, 8.3 and 13)."""
# select-tests: reads tests/settings_e2a_fixture.py tests/fixtures/settings/conversion/heavy_prose.md
import importlib.util
import json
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
    "unknown-key": document(heavy_jobs={"limits": {"synthetic-rejected-text": True}}),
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
        "agent_snapshot": settings.agent_snapshot(snap),
        "project_progress": settings.project_progress(snap),
        "compaction_stop": (settings.compaction_stop(snap), settings.nudge_bands(snap)),
        "setup_features": settings.setup_features(snap),
        "instruction_check": settings.instruction_check(snap),
        "heavy_jobs": (settings.heavy_limits(snap)[0]["load"], settings.heavy_gate(snap), settings.load_guard(snap)),
    }


OFF_VIEWS = {
    "delegation": {"delegation_mode": "suggest", "routing": "on", "auto_gate": "off"},
    "agent_snapshot": False,
    "project_progress": None,
    "compaction_stop": (None, (85, 95)),
    "setup_features": [],
    "instruction_check": False,
    "heavy_jobs": (25.0, (False, []), None),
}
ON_VIEWS = {
    "delegation": {"delegation_mode": "auto", "routing": "off", "auto_gate": "on"},
    "agent_snapshot": True,
    "project_progress": {},
    "compaction_stop": (50000, (70, 88)),
    "setup_features": ["quota"],
    "instruction_check": True,
    "heavy_jobs": (30.0, (True, [["synthetic", "work"]]), (42.0, 120.0)),
}


class SettingsStatesE2a(E2aRoot):
    def setUp(self):
        super().setUp()
        cores = mock.patch.object(os, "cpu_count", return_value=15)
        cores.start()
        self.addCleanup(cores.stop)

    def assert_states(self, snap, state, expected):
        actual = views(snap)
        for area, value in expected.items():
            with self.subTest(area=area, source=state):
                self.assertEqual(snap.state(area), state)
                self.assertEqual(actual[area], value)

    def test_unknown_keys_keep_converted_opt_ins_readable(self):
        self.host(E2A_MARKER)
        self.install(document(release_flow={"release_branch": True, "dev_build": False, "future_choice": ["new"]},
                              future_area={"choice": True}, **E2A_ON))
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            snap = settings.load()
            self.assertEqual(snap.state("release_flow"), "settings")
            self.assert_states(snap, "settings", ON_VIEWS)
            self.assertNotIn("future_area", snap.data)
            self.assertTrue(snap.data["release_flow"]["release_branch"])
            self.assertNotIn("future_choice", snap.data["release_flow"])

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

    @mock.patch.object(settings, "LEGACY_ONLY", True)
    def test_e2a_legacy_only_getters_never_open_the_data_root_file(self):
        self.host(E2A_MARKER + LEGACY_ON)
        self.install(document(**E2A_OFF))
        with mock.patch.object(settings.dr, "read_settings_file", side_effect=AssertionError("settings file opened")) as read:
            snap = settings.load()
            self.assertTrue(settings.LEGACY_ONLY)
            self.assert_states(snap, "legacy", {**ON_VIEWS, "project_progress": {"Project progress": "on"}})
            read.assert_not_called()

    def test_legacy_heavy_readers_ignore_embedded_prose(self):
        spec = importlib.util.spec_from_file_location("e2a_host_limits", REPO / "skills/verify/scripts/host_limits.py")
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


"""E2b source states at the reader wrappers (settings-file.md parts 5 and 8.3)."""
# select-tests: reads tests/fixtures/settings/
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
for folder in ("skills/setup/scripts", "skills/delegate/scripts", "scripts"):
    sys.path.insert(0, str(ROOT / folder))
import afk
import checkup
import delegate_env
import project_progress
import quota_probe as qp
import sandbox_policy as sp
import settings
import upgrade_state

MARKER = settings.MARKER_HEADING + "\n"
PROGRAM = "/opt/synthetic/claudealt"
DIGEST = hashlib.sha256(PROGRAM.encode()).hexdigest()
QUOTA = {
    "enabled": True,
    "agents": ["claude", "agy"],
    "changed": "2026-12-01T00:00:00.000001Z",
    "programs": {"claude": {"executable": PROGRAM, "resolved": PROGRAM, "resolved_digest": DIGEST}},
    "claude_configs": [{"label": "claudealt", "folder": "/opt/synthetic/old"}],
    "weekly_floors": {"claude/claudealt": 20},
}
SANDBOX = {"enabled": True, "srt": {"path": "/opt/synthetic/srt", "version": "1.2.3"},
           "extra_writable": ["/opt/synthetic/work"]}
ENVIRONMENT = {"claude": [{"name": "EXAMPLE_OPTION", "approved": False}],
               "codex": [{"name": "EXAMPLE_API_TOKEN", "approved": True}], "codex_home_row": True}
AWAY = {"hosts": ["Claude Code", "Codex"], "lease_hours": 3, "quota_floor_percent": 25,
        "third_party_instructions": "open", "default_branch": "open", "excerpts_leave_the_machine": "yes",
        "notices": ["limits-removed", "strict-removed"]}
ON = {"quota_probe": QUOTA, "sandbox": SANDBOX, "delegate_environment": ENVIRONMENT, "afk": AWAY}
HOST_ON = (
    "## Quota probe\n- Quota probe: on\n- Date: 2026-12-01\n- Agents: claude, agy\n"
    f"- Executable claude: {PROGRAM}\n- Resolved claude: {PROGRAM}\n- Resolved digest claude: {DIGEST}\n"
    "- Claude config: claudealt: /opt/synthetic/old\n- Weekly floor: claude/claudealt=20\n\n"
    "## Sandbox\n- Shared sandbox: on\n- srt: /opt/synthetic/srt, version 1.2.3\n"
    "- Extra writable: /opt/synthetic/work\n\n"
    "## Delegate environment\n- claude: EXAMPLE_OPTION\n- codex: EXAMPLE_API_TOKEN; approved: yes\n"
    "- codex: CODEX_HOME\n\n"
    "## afk\n- Hosts: Claude Code, Codex\n- Lease hours: 3\n- Quota floor percent: 25\n"
    "- Third-party instructions: open\n- Default branch: open\n- Excerpts leave the machine: yes\n"
    "- Max runs: 1\n- Mode: strict\n"
)
HOST_OFF = ("## Quota probe\n- Quota probe: off\n\n## Sandbox\n- Shared sandbox: off\n\n"
            "## Delegate environment\n- codex: none\n\n## afk\n- Excerpts leave the machine: no\n")
OFF = {"quota_probe": {"enabled": False}, "sandbox": {"enabled": False}, "delegate_environment": {"codex": []},
       "afk": {"excerpts_leave_the_machine": "no"}}
HEADER = {"schema": 1, "converted": "2026-12-01"}


class E2bStates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = account(self, Path(temp.name) / "home")
        self.root = home / ".finolabs/vibecode"
        self.root.mkdir(parents=True, mode=0o700)
        self.root.parent.chmod(0o700)
        self.host = self.root / "host.md"
        self.file = self.root / "settings.json"
        patch = mock.patch.dict(os.environ, {}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, data, mode=0o600):
        self.file.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        self.file.chmod(mode)

    def assert_states(self, state):
        snap = settings.load(canonical_only=True)
        self.assertEqual({area: snap.state(area) for area in ON}, dict.fromkeys(ON, state))
        return snap

    def parsed(self):
        return (qp.config(), qp.canonical_config(inventory=True), qp.canonical_config(strict=True), qp.weekly_floors(),
                sp.configuration(), delegate_env.environment_options("codex", {})[0], afk.read_settings(),
                project_progress.user_away(), tuple(upgrade_state.state(step)
                                                    for step in ("afk", "afk-decisions", "afk-section")))

    def assert_off(self, *, afk_present=False, strict_refuses=False):
        self.assertEqual(qp.config(), {})
        self.assertEqual(qp.canonical_config(inventory=True), {})
        if strict_refuses:
            with self.assertRaises(ValueError):
                qp.canonical_config(strict=True)
        else:
            self.assertEqual(qp.canonical_config(strict=True), {})
        self.assertEqual(qp.weekly_floors(), {})
        self.assertIsNone(sp.configuration())
        self.assertEqual(delegate_env.environment_options("codex", {"EXAMPLE_API_TOKEN": "example"})[:2], ([], {}))
        if afk_present:
            self.assertEqual(afk.settings()["Excerpts leave the machine"], "no")
            self.assertEqual(project_progress.user_away(), dict.fromkeys(("Third-party instructions", "Default branch"),
                                                                        "guard"))
        else:
            with self.assertRaisesRegex(ValueError, "afk setup is missing"):
                afk.read_settings()
            self.assertEqual(project_progress.user_away(), {})
            self.assertEqual(upgrade_state.state("afk"), upgrade_state.OPEN)
            self.assertEqual(upgrade_state.state("afk-decisions"), upgrade_state.OPEN)
            self.assertEqual(upgrade_state.state("afk-section"), upgrade_state.NOT_APPLICABLE)

    def test_e2b_legacy_none_and_converted_reader_values(self):
        self.host.write_text(HOST_ON)
        self.assert_states("legacy")
        legacy = self.parsed()
        self.assertEqual(legacy[0], {"claude": {"configs": {"claudealt": "/opt/synthetic/old"}},
                                     "agy": {"configs": {"default": None}}})
        self.assertEqual(legacy[1], legacy[0])
        self.assertEqual(legacy[3], {"claude/claudealt": 20})
        self.assertEqual(legacy[4]["writable"], ["/opt/synthetic/work"])
        self.assertEqual(legacy[5], ["EXAMPLE_API_TOKEN"])
        self.assertEqual(legacy[6][1], [afk.LIMITS_REMOVED, afk.STRICT_REMOVED])
        self.assertEqual(legacy[7], {"Third-party instructions": "open", "Default branch": "open"})
        self.assertEqual(legacy[8], (upgrade_state.DONE,) * 3)
        self.host.write_text("# Host\n")
        self.assert_states("none")
        self.assert_off()

        self.write({**HEADER, **ON})
        self.host.write_text(MARKER)
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            self.assert_states("settings")
            self.assertEqual(self.parsed(), legacy)

    def test_e2b_revoked_and_stale_sections_cannot_restore_opt_ins(self):
        self.host.write_text(HOST_ON)
        self.assert_states("legacy")
        self.write({**HEADER, **ON})
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            for text in (MARKER + HOST_OFF, HOST_OFF, None):
                if text is None:
                    self.host.unlink()
                else:
                    self.host.write_text(text)
                self.assert_states("settings")
                self.assertTrue(qp.config())
                self.assertIsNotNone(sp.configuration())
                self.assertEqual(delegate_env.environment_options("codex", {})[0], ["EXAMPLE_API_TOKEN"])
                self.assertEqual(afk.settings()["Excerpts leave the machine"], "yes")
            self.write({**HEADER, **OFF})
            for text in (MARKER + HOST_ON, HOST_ON, None):
                if text is None:
                    self.host.unlink()
                else:
                    self.host.write_text(text)
                self.assert_states("settings")
                self.assert_off(afk_present=True)

            self.host.write_text(MARKER + HOST_ON)
            self.file.unlink()
            self.assert_states("missing")
            self.assert_off()
            self.write(HEADER)
            self.assert_states("missing")  # file is valid but each area is absent
            self.assert_off()
            self.write({**HEADER, **ON, "schema": settings.SCHEMA + 1})
            self.assert_states("unsupported")
            self.assert_off(strict_refuses=True)

    def test_e2b_every_refusal_class_leaves_all_wrappers_off(self):
        self.host.write_text(MARKER + HOST_ON)
        cases = {
            "json": b"{",
            "repeat": b'{"schema":1,"schema":1}',
            "size": b" " * (settings.MAX_BYTES + 1),
            "unknown-key": {**HEADER, **ON, "heavy_jobs": {"limits": {"fixture-decoy": True}}},
            "type": {**HEADER, **ON, "afk": {"hosts": True}},
            "bound": {**HEADER, **ON, "afk": {"lease_hours": 25}},
            "date": {**HEADER, **ON, "converted": "2026-02-30"},
            "count": {**HEADER, **ON, "sandbox": {"antigravity_desktop": ["/opt/synthetic/node"]}},
            "path": {**HEADER, **ON, "sandbox": {"extra_writable": ["relative"]}},
            "required": {**HEADER, **ON, "sandbox": {"enabled": True}},
            "file": {**HEADER, **ON},
        }
        self.assertEqual(set(cases), set(settings.CLASSES))
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            for word, data in cases.items():
                with self.subTest(word=word):
                    self.write(data, 0o644 if word == "file" else 0o600)
                    snap = self.assert_states("invalid")
                    self.assertEqual(snap.word, word)
                    self.assertIn(f"settings invalid: {word}", settings.show(snap))
                    self.assertNotIn("fixture-decoy", "\n".join(settings.show(snap)))
                    self.assert_off(strict_refuses=True)

    @mock.patch.object(settings, "LEGACY_ONLY", True)
    def test_e2b_wrappers_do_not_open_settings_in_legacy_only_mode(self):
        self.host.write_text(MARKER + HOST_ON)
        self.write({**HEADER, **OFF})
        with mock.patch.object(settings.dr, "read_settings_file", side_effect=AssertionError("opened")) as read:
            self.assert_states("legacy")
            self.assertTrue(self.parsed()[0])
            self.assertIsNotNone(sp.configuration())
            self.assertEqual(afk.settings()["Excerpts leave the machine"], "yes")
            read.assert_not_called()

    def test_e2b_quota_doctor_checks_all_selected_commands(self):
        self.host.write_text(HOST_ON)
        with mock.patch.object(qp, "checked_executable", return_value=[PROGRAM]):
            legacy = checkup.quota_config()
            self.assertEqual(legacy, ("config: claude ok, agy ok", False))
            self.host.write_text(MARKER)
            self.write({**HEADER, "quota_probe": QUOTA})
            with mock.patch.object(settings, "_TEST_JSON_PATH", True):
                self.assertEqual(checkup.quota_config(), legacy)

    def test_e2b_afk_digest_and_retired_notices_survive_conversion(self):
        raw = (ROOT / "tests/fixtures/settings/conversion/afk_retired.md").read_bytes()
        self.host.write_bytes(raw)
        before, notices = afk.read_settings()
        self.assertTrue(notices)
        stored, host = settings.build_conversion(raw, settings.datetime.date(2026, 12, 8))
        self.host.write_bytes(host)
        self.write(stored)
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            after, converted_notices = afk.read_settings()
            self.assertEqual(afk.digest(before), afk.digest(after))
            self.assertEqual(notices, converted_notices)

    def test_e2b_routing_evidence_discards_out_captured_before_rebind(self):
        current = qp.timestamp("2026-12-01T00:10:00Z")
        cached = {"claude": {"claudealt": {
            "measured": qp.stamp(current), "source": "claude-usage",
            "groups": [qp.group("week-all", "weekly", 0.01, qp.stamp(current + qp.timedelta(days=1)))],
        }}}
        self.host.write_text(MARKER)
        self.write({**HEADER, "quota_probe": QUOTA})
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, "quota.json", cached)
        real_read = qp.read_cache

        def publish_after_capture(*args, **kwargs):
            old = real_read(*args, **kwargs)
            rebound = copy.deepcopy(QUOTA)
            rebound["claude_configs"][0]["folder"] = "/opt/synthetic/new"
            rebound["changed"] = "2026-12-01T00:10:00.123456Z"
            replacement = self.root / "next.json"
            replacement.write_text(json.dumps({**HEADER, "quota_probe": rebound}))
            replacement.chmod(0o600)
            os.replace(replacement, self.file)
            return old

        with mock.patch.object(settings, "_TEST_JSON_PATH", True), mock.patch.object(qp, "now", return_value=current):
            lines, labels = qp.routing_evidence(environment=False)
            self.assertEqual(qp.quota_state(lines, "claude", configured=labels["claude"]), "out")
            with mock.patch.object(qp, "read_cache", side_effect=publish_after_capture):
                lines, labels = qp.routing_evidence(environment=False)
            self.assertEqual(labels["claude"], {"claudealt"})
            self.assertEqual(qp.config()["claude"]["configs"], {"claudealt": "/opt/synthetic/new"})
            self.assertEqual(qp.quota_state(lines, "claude", configured=labels["claude"]), "unknown")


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
            ("unknown-key", dict(off, heavy_jobs={"limits": {"unexpected": True}}), 0o600),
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

    @mock.patch.object(settings, "LEGACY_ONLY", True)
    def test_legacy_only_does_not_open_settings_and_keeps_legacy_views(self):
        self.host.write_text(MARKER + "\n" + REVIEWS + "\n" + AGENTS)
        self.write({"schema": 1, "converted": DATE, "reviews": {"auto_merge": {"value": "off", "date": DATE}},
                    "agents": {}})
        with mock.patch.object(settings, "_TEST_JSON_PATH", False), \
                mock.patch.object(settings.dr, "read_settings_file", side_effect=AssertionError("settings opened")):
            self.assertTrue(settings.LEGACY_ONLY)
            self.assert_readings("legacy", enabled=True, limits=(3, 2), model="custom-model")


class E2cRoutingReaders(E2aRoot):
    def test_matrix_checker_and_doctor_keep_inventory_when_host_file_is_lost(self):
        import checkup
        import decision_matrix as dm

        self.install(document(agents={"inventory": {"codex": {"present": "yes", "allowed_models": "custom-one"}}}))
        snap = settings.load(canonical_only=True)
        status, _, text = checkup.canonical_matrix(snap)
        self.assertEqual(status, "ok")
        self.assertEqual(text, "")
        self.assertIs(settings.snapshot_for(text), snap)
        self.assertEqual(dm.Checker({}, text, datetime.date.today()).allowed,
                         {"codex": ["custom-one"]})

    def test_review_and_reach_consumers_keep_one_snapshot(self):
        import review_config
        import run_choice
        import matrix_setup

        day = '2026-11-30'
        legacy = ('## Agents on this machine\nCoordinator: Codex\n'
                  '| Codex | yes | 1 | custom-model | 2026-11-30 |\n'
                  '## Coordinators and reach\n| Coordinator | Claude Code |\n| Codex | No (blocked) |\n'
                  '## Review posting\n- codex: yes (checked 2026-11-30)\n'
                  '## Reviews\n- Same-family security fallback: yes (2026-11-30)\n- Rework limit: 2\n')
        self.host(legacy)
        raw, prose = settings.build_conversion(legacy.encode(), datetime.date.fromisoformat(day))

        def views(text):
            return (review_config.machine_families(text), run_choice.unreachable(text),
                    review_config.read_posting(text), review_config.security_fallback(text),
                    review_limits.rework_limit(text), matrix_setup.inventory_rows(text))

        expected = (({'codex'}, {'codex'}), ('codex', {'claude'}), {'codex': 'yes'}, True, 2,
                    ('codex', {'codex': (True, day)}))
        self.assertEqual(views(review_config.host_text()), expected)
        self.host(prose.decode() + legacy)
        with mock.patch.object(settings, '_TEST_JSON_PATH', True):
            self.install(raw)
            captured = review_config.host_text()
            for replacement in (None, document(), b'{', {**document(), 'schema': 2}):
                if replacement is None:
                    self.path.unlink()
                else:
                    self.install(replacement)
                self.assertEqual(views(captured), expected)
                self.assertEqual(views(review_config.host_text()),
                                 ((set(), set()), (None, set()), {}, False, 4, (None, None)))

class ActivationDiagnostics(E2aRoot):
    def test_doctor_reports_source_classes_and_only_visible_stale_sections(self):
        import checkup
        import upgrade_state
        self.host("## Reviews\n- Rework limit: 4\n")
        self.assertEqual(upgrade_state.state("settings-file"), upgrade_state.OPEN)
        self.install(document(reviews={"rework_limit": 2}))
        self.host("## Notes\n```md\n## Instruction check\n```\n## Reviews\nprivate-decoy\n")
        item = checkup.settings_evidence(settings.load(canonical_only=True))
        self.assertIn("reviews source=settings", item["reason"])
        self.assertIn("stale section: reviews", item["reason"])
        self.assertNotIn("stale section: instruction_check", item["reason"])
        self.assertNotIn("private-decoy", item["reason"])
        # A visible stale section keeps the step open: host.md must hold prose only.
        self.assertEqual(upgrade_state.state("settings-file"), upgrade_state.OPEN)
        self.host("## Notes\n```md\n## Instruction check\n```\n")
        self.assertEqual(upgrade_state.state("settings-file"), upgrade_state.DONE)
        self.install(document(heavy_jobs={"limits": {"private-decoy": True}}))
        item = checkup.settings_evidence(settings.load(canonical_only=True))
        self.assertIn("settings invalid: unknown-key", item["reason"])
        self.assertNotIn("private-decoy", item["reason"])

    def test_doctor_names_the_conversion_backup_after_settings_loss(self):
        import checkup
        from settings_writer import BACKUPS, transact

        self.host("## Reviews\n- Rework limit: 2\n")
        transact("convert", token=transact("convert").token)
        backups = self.root / BACKUPS
        conversion = next(backups.glob("*-host.md"))
        later = backups / "99991231T235959999999Z-host.md"
        later.write_text("Later prose.\n")
        later.chmod(0o600)
        self.path.unlink()
        reason = checkup.settings_evidence(settings.load(canonical_only=True))["reason"]
        self.assertIn("host backup: " + conversion.name, reason)
        self.assertNotIn(later.name, reason)

    def test_metrics_purge_preserves_both_settings_backups(self):
        import fnl_metrics
        from settings_writer import BACKUPS, transact
        self.host("## Reviews\n- Rework limit: 4\n")
        transact("convert", token=transact("convert").token)
        args = dict(area="reviews", value={"rework_limit": 2})
        transact("set", token=transact("set", **args).token, **args)
        backups = self.root / BACKUPS
        kept = {p.name: p.read_bytes() for p in backups.iterdir()}
        self.assertEqual(len([name for name in kept if name.endswith(("-host.md", "-settings.json"))]), 2)
        self.assertIn("conversion-host", kept)
        fnl_metrics.purge_store()
        fnl_metrics.purge_canonical()
        self.assertEqual(kept, {p.name: p.read_bytes() for p in backups.iterdir()})


class ConvertedConsentStates(E2aRoot):
    def consent_answers(self):
        snap = settings.load(canonical_only=True)
        try:
            away = settings.afk(snap)[0]
        except ValueError as error:
            self.assertEqual(str(error), "afk setup is missing")
            away = {}
        sandbox = settings.sandbox(snap)
        return {
            "delegation.auto_gate": settings.delegation(snap)["auto_gate"] == "on",
            "heavy_jobs.gate.enabled": settings.heavy_gate(snap)[0],
            "heavy_jobs.load_guard.enabled": settings.load_guard(snap) is not None,
            "project_progress.enabled": settings.project_progress(snap) is not None,
            "agent_snapshot.enabled": settings.agent_snapshot(snap),
            "instruction_check.enabled": settings.instruction_check(snap),
            "compaction_stop.enabled": settings.compaction_stop(snap) is not None,
            "quota_probe.enabled": bool(settings.quota_probe(snap, inventory=True)),
            "sandbox.enabled": sandbox is not None,
            "sandbox.network.github.com": bool(sandbox and "github.com" in sandbox["hosts"]),
            "reviews.auto_merge": settings.auto_merge(snap),
            "reviews.same_family_security_fallback": settings.security_fallback(snap),
            **{f"review_posting.{family}": settings.review_posting(snap).get(family) == "yes"
               for family in settings.FAMILIES},
            "afk.excerpts_leave_the_machine": away.get("Excerpts leave the machine") == "yes",
            "afk.default_branch": away.get("Default branch") == "open",
            "afk.third_party_instructions": away.get("Third-party instructions") == "open",
            "delegate_environment.codex_home_row": settings.delegate_environment("codex", snap)[1],
            "delegate_environment.claude.EXAMPLE_OPTION": "EXAMPLE_OPTION" in settings.delegate_environment("claude", snap)[0],
            "delegate_environment.codex.EXAMPLE_API_TOKEN": "EXAMPLE_API_TOKEN" in settings.delegate_environment("codex", snap)[0],
        }

    def test_writer_revocations_survive_every_source_state_until_confirmed_rollback(self):
        import checkup
        from settings_writer import transact

        template = (REPO / "tests/fixtures/settings/legacy/template.md").read_text()
        posting = "\n".join(f"- {family}: yes (checked 2026-12-01)" for family in settings.FAMILIES)
        original = (template.replace("- Project progress: off", "- Project progress: on")
                    .replace("- claude: yes (checked 2026-12-01)\n- codex: no (checked 2026-12-01)", posting)
                    + "\n" + HOST_ON)
        original = original.replace("- Shared sandbox: on\n", "- Shared sandbox: on\n- Network: api.github.com, github.com\n")
        disabled = template + "\n" + HOST_OFF
        for before, after in (("\n## Auto gate\n\non\n", "\n## Auto gate\n\noff\n"),
                              ("- Heavy-job gate: on", "- Heavy-job gate: off"),
                              ("- Load guard: on", "- Load guard: off"),
                              ("- Snapshot: on", "- Snapshot: off"),
                              ("- Enabled: yes", "- Enabled: no"),
                              ("- Instruction check: on", "- Instruction check: off"),
                              ("- Same-family security fallback: yes", "- Same-family security fallback: no"),
                              ("- Auto-merge: on", "- Auto-merge: off"),
                              ("- claude: yes (checked", "- claude: no (checked")):
            disabled = disabled.replace(before, after)
        self.host(original)
        initial = self.consent_answers()
        self.assertTrue(all(initial.values()), initial)
        off = dict.fromkeys(initial, False)
        self.host(disabled)
        self.assertEqual(self.consent_answers(), off)
        self.host(original)
        preview = transact("convert")
        transact("convert", token=preview.token)
        marker = self.host_path.read_text()
        on = self.consent_answers()
        self.assertEqual(on, initial)
        areas = sorted({key.split(".")[0] for key in on})

        for stale in (original, disabled):
            with self.subTest(stale="on" if stale == original else "off", stored="on"):
                self.host(marker + stale)
                self.assertEqual(self.consent_answers(), on)
                self.host(stale)
                self.assertEqual(self.consent_answers(), on)
                self.host_path.unlink()
                self.assertEqual(self.consent_answers(), on)
        self.host(marker)
        for area in areas:
            value = {"enabled": False} if area == "project_progress" else {}
            update = transact("set", area=area, value=value)
            transact("set", area=area, value=value, token=update.token)

        revoked = self.path.read_bytes()
        for stale in (original, disabled):
            with self.subTest(stale="on" if stale == original else "off", stored="off"):
                self.install(revoked)
                self.host(stale)
                self.assertEqual(self.consent_answers(), off)
                self.host_path.unlink()
                self.assertEqual(self.consent_answers(), off)
                self.host(marker + stale)
                self.assertEqual(self.consent_answers(), off)
                snap = settings.load(canonical_only=True)
                reason = checkup.settings_evidence(snap)["reason"]
                for area in areas:
                    self.assertIn(f"stale section: {area}", reason)

                self.path.unlink()
                self.assertEqual(self.consent_answers(), off)
                for word, raw in {**BAD_DOCUMENTS, "unsupported": {**document(), "schema": 2}}.items():
                    with self.subTest(refused=word):
                        self.install(raw, mode=0o644 if word == "file" else 0o600)
                        refused = settings.load(canonical_only=True)
                        if word == "unsupported":
                            self.assertEqual(refused.source, word)
                        else:
                            self.assertEqual(refused.word, word)
                        self.assertEqual(self.consent_answers(), off)
                        self.host(stale)
                        self.assertEqual(self.consent_answers(), off)
                        self.host_path.unlink()
                        self.assertEqual(self.consent_answers(), off)
                        self.host(marker + stale)
                for area in areas:
                    with self.subTest(absent=area):
                        remaining = json.loads(revoked)
                        del remaining[area]
                        self.install(remaining)
                        self.assertEqual(settings.state(area), "missing")
                        self.assertEqual(self.consent_answers(), off)
                        self.host(stale)
                        self.assertEqual(self.consent_answers(), off)
                        self.host_path.unlink()
                        self.assertEqual(self.consent_answers(), off)
                        self.host(marker + stale)

        self.host(marker)
        self.install(revoked)
        restore = transact("rollback", target="host")
        self.assertEqual(set(restore.consent), set(on))
        with self.assertRaisesRegex(ValueError, "separate consent required"):
            transact("rollback", target="host", token=restore.token)
        self.assertEqual(self.consent_answers(), off)
        transact("rollback", target="host", token=restore.token, approvals=restore.consent)
        self.assertEqual(self.consent_answers(), on)
