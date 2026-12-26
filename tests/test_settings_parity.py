"""Legacy parity of scripts/settings.py against the frozen baseline readers (docs/specs/settings-file.md part 8.3
item 1), and the legacy-only test of part 5."""
# select-tests: reads tests/fixtures/settings/
import datetime
import importlib.util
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
FIXTURES = ROOT / "tests" / "fixtures" / "settings"
BASELINE = FIXTURES / "baseline"
CORE_DEFAULTS = {"load": 25.0, "light_load": 15.0, "light_slots": 5}
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(BASELINE))
import data_root  # noqa: E402
import settings  # noqa: E402

BASE = {}
for path in sorted(BASELINE.glob("baseline_*.py")):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    BASE[path.stem[len("baseline_"):]] = module

ENV = ("ORCHESTRATION_HOST_CONFIG", "FNL_DELEGATION_MODE", "FNL_ROUTING", "FNL_AUTO_GATE", "FNL_LOAD_GUARD",
       "FNL_AGENT_SNAPSHOT", "FNL_PROGRESS", "FNL_QUOTA_PROBE", "FNL_SHARED_SANDBOX")


def outcome(call):
    try:
        return "value", call()
    except Exception as error:  # the exception class is part of the answer
        return "raises", type(error)


def expected_heavy_limits(text):
    values, lines = BASE["host_limits"].heavy_limits(text)
    values.update({key: value for key, value in CORE_DEFAULTS.items() if key not in lines})
    return values, lines


class TemporaryRoot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        patcher = mock.patch.object(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(self.home)))
        patcher.start()
        self.addCleanup(patcher.stop)
        cores = mock.patch.object(os, "cpu_count", return_value=15)
        cores.start()
        self.addCleanup(cores.stop)
        env = mock.patch.dict(os.environ, {})
        env.start()
        self.addCleanup(env.stop)
        for name in ENV:
            os.environ.pop(name, None)
        self.root = self.home / ".finolabs" / "vibecode"
        self.root.mkdir(parents=True, mode=0o700)
        os.chmod(self.home / ".finolabs", 0o700)

    def host(self, text):
        path = self.root / "host.md"
        path.write_text(text)
        os.chmod(path, 0o600)


class LegacyParity(TemporaryRoot):
    def views(self, today):
        b = BASE
        text = b["review_limits"].host_text()
        snap = settings.load()

        def quota_floors():
            # This fixture records a Claude floor without an executable digest.
            # The floor now belongs to the selected install regardless of the old path fields.
            if "- Weekly floor: claude/claudealt=15" in b["quota_probe"].section(text):
                return {"claude/claudealt": 15}
            return b["quota_probe"].weekly_floors()

        return [
            ("delegation", lambda: b["mode"].effective(), lambda: settings.delegation(snap)),
            ("delegation details", lambda: b["mode"].effective(details=True),
             lambda: settings.delegation(snap, details=True)),
            ("delegation without environment", lambda: b["mode"].effective(details=True, environment=False),
             lambda: settings.delegation(snap, details=True, environment=False)),
            ("delegation gate", lambda: b["mode"].effective(keys=["auto_gate", "delegation_mode"], gate_opt_in=True),
             lambda: settings.delegation(snap, keys=["auto_gate", "delegation_mode"], gate_opt_in=True)),
            ("review settings", lambda: b["review_limits"].review_settings(text), lambda: settings.review_settings(snap)),
            ("routing review settings", lambda: b["review_limits"].review_settings(b["review_limits"].routing_host_text()),
             lambda: settings.routing_review_settings(snap)),
            ("rework limit", lambda: b["review_limits"].rework_limit(text), lambda: settings.rework_limit(snap)),
            ("fix-now cap", lambda: b["review_limits"].fix_now_cap(text), lambda: settings.fix_now_cap(snap)),
            ("review test modules", lambda: b["review_limits"].review_test_modules(text),
             lambda: settings.review_test_modules(snap)),
            ("PR size limit", lambda: b["review_limits"].pr_size_limit(text), lambda: settings.pr_size_limit(snap)),
            ("fallback", lambda: b["review_config"].security_fallback(text, today),
             lambda: settings.security_fallback(snap, today)),
            ("auto-merge", lambda: b["review_config"].auto_merge(text, today), lambda: settings.auto_merge(snap, today)),
            ("posting", lambda: b["review_config"].read_posting(text, today), lambda: settings.review_posting(snap, today)),
            ("families", lambda: b["review_config"].machine_families(text), lambda: settings.agents(snap)),
            ("matrix inventory", lambda: b["matrix_setup"].inventory_rows(text), lambda: settings.matrix_inventory(snap)),
            ("matrix models", lambda: b["matrix_setup"].allowed_models(text), lambda: settings.matrix_allowed_models(snap)),
            ("matrix posting", lambda: b["matrix_setup"].posting_summary(text), lambda: settings.matrix_posting_summary(snap)),
            ("coordinator", lambda: b["run_choice"].coordinator(text), lambda: settings.coordinator(snap)),
            ("reach", lambda: b["run_choice"].unreachable(text), lambda: settings.reach(snap)),
            ("reach own", lambda: b["run_choice"].unreachable(text, "claude"), lambda: settings.reach(snap, "claude")),
            ("heavy limits", lambda: expected_heavy_limits(text), lambda: settings.heavy_limits(snap)),
            ("heavy gate", lambda: b["heavy_gate_hook"].gate_on(), lambda: settings.heavy_gate(snap)),
            ("load guard reading", lambda: b["load_guard_config"].reading(text), lambda: settings.load_guard_reading(snap)),
            ("load guard", lambda: b["load_guard_config"].configuration(), lambda: settings.load_guard(snap)),
            ("snapshot pause", lambda: b["pause"].host_section_on(), lambda: settings.agent_snapshot(snap)),
            ("project progress", lambda: b["project_progress"].config(), lambda: settings.project_progress(snap)),
            ("compaction stop", lambda: b["compact_stop_hook"].limit_bytes(text), lambda: settings.compaction_stop(snap)),
            ("nudge bands", b["compaction_bands"].configured, lambda: settings.nudge_bands(snap)),
            ("setup features", lambda: b["setup_features"].declined(), lambda: settings.setup_features(snap)),
            ("instruction check", lambda: b["checkup"].instruction_consent(text), lambda: settings.instruction_check(snap)),
            ("quota inventory", lambda: b["quota_probe"].canonical_config(inventory=True),
             lambda: settings.quota_probe(snap, inventory=True)),
            ("quota inventory strict", lambda: b["quota_probe"].canonical_config(inventory=True, strict=True),
             lambda: settings.quota_probe(snap, inventory=True, strict=True)),
            ("quota executable strict", lambda: b["quota_probe"].canonical_config(inventory=True, strict=True),
             lambda: settings.quota_probe(snap, strict=True)),
            ("quota canonical", lambda: b["quota_probe"].canonical_config(inventory=True), lambda: settings.quota_probe(snap)),
            ("quota executable", lambda: b["quota_probe"].canonical_config(inventory=True), lambda: settings.quota_config(snap)),
            ("quota floors", quota_floors, lambda: settings.weekly_floors(snap)),
            ("sandbox", b["sandbox_policy"].configuration, lambda: settings.sandbox(snap)),
            ("afk", b["afk"].read_settings, lambda: settings.afk(snap)),
            ("afk preview", b["project_progress"].user_away, lambda: settings.afk_preview(snap)),
        ] + [
            (f"delegate environment {family}", lambda f=family: b["delegate_env"].parse_section(text, f),
             lambda f=family: settings.delegate_environment(f, snap)) for family in settings.FAMILIES
        ]

    def revision_views(self, today):
        """The e5cec10 views, with narrowly scoped expectations for later changes."""
        b = BASE
        text = b["e5_review_limits"].host_text()
        snap = settings.load()
        for name, old, new in self.views(today):
            if name in ("delegation without environment", "nudge bands",
                        "review test modules", "PR size limit"):
                # These views did not exist at e5cec10. The refreshed views test them separately.
                continue
            if name == "delegation":
                old = b["e5_mode"].effective
            elif name == "delegation details":
                old = lambda: b["e5_mode"].effective(details=True)
            elif name == "delegation gate":
                old = lambda: b["e5_mode"].effective(keys=["auto_gate", "delegation_mode"], gate_opt_in=True)
            elif name in ("review settings", "routing review settings", "rework limit", "fix-now cap"):
                values, lines = b["e5_review_limits"].review_settings(text)
                if "Rework limit" not in lines:
                    values["Rework limit"] = 4  # Review rounds Q6, 08/12/2026.
                if name in ("review settings", "routing review settings"):
                    # These two keys were added by cc5e6184. Keep the old answer for all existing keys.
                    refreshed_values, refreshed_lines = b["review_limits"].review_settings(text)
                    for key in ("Review test modules", "PR size limit"):
                        values[key] = refreshed_values[key]
                        if key in refreshed_lines:
                            lines[key] = refreshed_lines[key]
                    old = lambda: (values, lines)
                elif name == "rework limit":
                    old = lambda: values["Rework limit"]
                else:
                    old = lambda: b["e5_review_limits"].fix_now_cap(text)
            elif name == "heavy limits":
                values, lines = b["e5_host_limits"].heavy_limits(text)
                # The unit-test tier and shared light slots added four keys after e5cec10.
                refreshed_values, refreshed_lines = expected_heavy_limits(text)
                for key in ("unit_test_memory_gb", "unit_test_ceiling_gb", "light_slots", "light_load"):
                    values[key] = refreshed_values[key]
                    if key in refreshed_lines:
                        lines[key] = refreshed_lines[key]
                old = lambda: (values, lines)
            yield name, outcome(old), outcome(new)
        yield "canonical delegation", outcome(lambda: b["e5_mode"].effective(gate_opt_in=True)), \
            outcome(lambda: settings.delegation_canonical(snap))

    def provenance(self, text):
        values, lines = BASE["review_limits"].review_settings(text)
        heavy, heavy_lines = BASE["host_limits"].heavy_limits(text)
        expected = {("reviews", key): lines.get(key) for key in values}
        expected.update({("heavy_jobs", key): heavy_lines.get(key) for key in heavy})
        expected[("heavy_jobs", "Load guard")] = BASE["load_guard_config"].reading(text)[1]
        result = {key: f"host config line {line}" if line else "built-in default" for key, line in expected.items()}
        for key in CORE_DEFAULTS:
            if key not in heavy_lines:
                result[("heavy_jobs", key)] = "15 logical cores"
        return result

    def compare(self, label):
        today = datetime.date.today()
        for view, old, new in self.views(today):
            with self.subTest(fixture=label, view=view):
                self.assertEqual(outcome(old), outcome(new))
        text = BASE["review_limits"].host_text()
        snap = settings.load()
        for (area, key), expected in self.provenance(text).items():
            with self.subTest(fixture=label, provenance=key):
                self.assertEqual(settings.provenance(area, key, snap), expected)

    def test_every_fixture_every_view(self):
        fixtures = sorted(FIXTURES.glob("*/*.md"))
        self.assertGreaterEqual(len(fixtures), 50)
        for path in fixtures:
            self.host(path.read_text())
            if settings.has_marker(path.read_text()):
                # The marker alone makes an install converted (part 4.3, activated by b412721b), so with no settings
                # file every area reads missing; the frozen readers stay its reference in legacy-only mode.
                snap = settings.load()
                with self.subTest(fixture=path.stem, view="activated states"):
                    self.assertEqual({settings.state(area, snap) for area in settings.AREAS}, {"missing"})
                with mock.patch.object(settings, "LEGACY_ONLY", True):
                    self.compare(path.stem)
                continue
            self.compare(path.stem)

    def test_every_fixture_against_named_revision(self):
        fixtures = sorted(FIXTURES.glob("*/*.md"))
        self.assertGreaterEqual(len(fixtures), 50)
        with mock.patch.object(settings, "LEGACY_ONLY", True):
            for path in fixtures:
                self.host(path.read_text())
                for view, old, new in self.revision_views(datetime.date.today()):
                    with self.subTest(fixture=path.stem, view=view):
                        self.assertEqual(old, new)

    def test_missing_host_file(self):
        self.compare("no host.md")

    def test_routing_propagates_a_host_read_error_but_advice_uses_defaults(self):
        self.host("")
        (self.root / "host.md").write_bytes(b"\xff")
        b = BASE["review_limits"]
        snap = settings.load()
        with self.assertRaises(UnicodeDecodeError):
            b.routing_host_text()
        with self.assertRaises(UnicodeDecodeError):
            settings.routing_review_settings(snap)
        self.assertEqual(settings.review_settings(snap), b.review_settings(b.host_text()))

    def test_environment_overrides(self):
        self.host((FIXTURES / "legacy" / "template.md").read_text())
        for name, value in (("FNL_DELEGATION_MODE", "manual"), ("FNL_ROUTING", "on"), ("FNL_AUTO_GATE", "off"),
                            ("FNL_LOAD_GUARD", "off"), ("FNL_AGENT_SNAPSHOT", "off"), ("FNL_PROGRESS", "off"),
                            ("FNL_DELEGATION_MODE", "bogus")):
            with mock.patch.dict(os.environ, {name: value}):
                self.compare(name)

    def test_separate_override_file(self):
        self.host((FIXTURES / "legacy" / "template.md").read_text())
        other = self.home / "other.md"
        other.write_text("## Delegation mode\n\nmanual\n\n## Auto gate\n\noff\n")
        with mock.patch.dict(os.environ, {"ORCHESTRATION_HOST_CONFIG": str(other)}):
            self.compare("separate override")
            self.assertEqual(settings.delegation()["delegation_mode"], "manual")
            self.assertEqual(settings.delegation_canonical()["delegation_mode"], "auto")
            self.assertEqual(settings.delegation()["auto_gate"], "on")

    def test_every_area_is_legacy_or_none(self):
        self.host((FIXTURES / "legacy" / "absent_sections.md").read_text())
        snap = settings.load()
        self.assertEqual(snap.state("reviews"), "legacy")
        self.assertEqual({snap.state(area) for area in settings.AREAS if area != "reviews"}, {"none"})


class LegacyOnly(TemporaryRoot):
    """Part 5: a valid settings file beside a host.md that says otherwise is never opened."""

    def test_valid_file_is_never_opened(self):
        self.host((FIXTURES / "legacy" / "template.md").read_text())
        stored = {"schema": 1, "converted": "2026-12-01",
                  "delegation": {"mode": "manual", "routing": "on", "auto_gate": "off"},
                  "reviews": {"rework_limit": 4, "fix_now_cap": 1,
                              "auto_merge": {"value": "off", "date": "2026-12-01"}},
                  "heavy_jobs": {"gate": {"enabled": False}, "load_guard": {"enabled": False}},
                  "agent_snapshot": {"enabled": False}, "project_progress": {"enabled": True},
                  "compaction_stop": {"enabled": False}, "instruction_check": {"enabled": False}}
        path = self.root / "settings.json"
        path.write_text(json.dumps(stored))
        os.chmod(path, 0o600)
        settings.check(path.read_bytes(), os.stat(path))  # the file itself is valid
        opened = []
        real_open = os.open

        def watch(name, *args, **kwargs):
            if os.path.basename(str(name)) == "settings.json":
                opened.append(name)
            return real_open(name, *args, **kwargs)

        with mock.patch.object(settings, "LEGACY_ONLY", True), mock.patch.object(os, "open", watch), \
                mock.patch.object(data_root, "read_settings_file", side_effect=AssertionError("opened")):
            snap = settings.load()
            today = datetime.date.today()
            self.assertTrue(snap.converted)
            self.assertEqual({snap.state(area) for area in settings.AREAS}, {"legacy", "none"})
            self.assertEqual(settings.delegation(snap)["delegation_mode"], "auto")
            self.assertEqual(settings.rework_limit(snap), 3)
            self.assertTrue(settings.auto_merge(snap, today))
            self.assertEqual(settings.heavy_gate(snap), (True, [["make", "test"]]))
            self.assertIsNotNone(settings.load_guard(snap))
            self.assertTrue(settings.agent_snapshot(snap))
            self.assertIsNone(settings.project_progress(snap))
            self.assertEqual(settings.compaction_stop(snap), 400000)
            self.assertTrue(settings.instruction_check(snap))
            for line in settings.show(snap):
                self.assertRegex(line, r"^[a-z_]+ source=(legacy|none)$")
        self.assertEqual(opened, [])


if __name__ == "__main__":
    unittest.main()
