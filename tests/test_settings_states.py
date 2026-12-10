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
        snap = settings.load(canonical=True)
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
        self.assertEqual(legacy[0], {"claude": {"executable": PROGRAM, "resolved": PROGRAM, "interpreter": None,
                                                "configs": {"claudealt": "/opt/synthetic/old"}}})
        self.assertEqual(legacy[1]["agy"], {"configs": {"default": None}})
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
            "unknown-key": {**HEADER, **ON, "extra": "fixture-decoy"},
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

    def test_e2b_wrappers_do_not_open_settings_in_legacy_only_mode(self):
        self.host.write_text(MARKER + HOST_ON)
        self.write({**HEADER, **OFF})
        with mock.patch.object(settings.dr, "read_settings_file", side_effect=AssertionError("opened")) as read:
            self.assert_states("legacy")
            self.assertTrue(self.parsed()[0])
            self.assertIsNotNone(sp.configuration())
            self.assertEqual(afk.settings()["Excerpts leave the machine"], "yes")
            read.assert_not_called()

    def test_e2b_quota_doctor_keeps_its_unconfirmed_inventory_view(self):
        self.host.write_text(HOST_ON)
        with mock.patch.object(qp, "program_change", return_value=None), \
                mock.patch.object(qp, "checked_executable", return_value=[PROGRAM]):
            legacy = checkup.quota_config()
            self.assertEqual(legacy, ("config: claude ok, agy confirmation missing; run /setup quota again", True))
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
