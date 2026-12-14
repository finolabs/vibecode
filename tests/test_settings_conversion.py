"""Dark-reader conversion proofs (settings-file.md parts 8.1 and 8.3)."""
from contextlib import ExitStack, nullcontext
import datetime
import json
import os
import sys
from types import SimpleNamespace
from unittest import mock

# select-tests: reads tests/fixtures/settings/
from tests import test_settings_parity as legacy

settings = legacy.settings
TODAY = datetime.date(2026, 12, 8)
MARKER = (b"## Machine settings\n\nConverted on 2026-12-08: machine-read settings live in settings.json beside "
          b"this file; this file keeps prose only.\n")

REFUSALS = [
    ("conversion", "heavy_fenced", "heavy_jobs ambiguous"),
    ("conversion", "heavy_span", "heavy_jobs ambiguous"),
    ("conversion", "heavy_prose", "heavy_jobs ambiguous"),
    ("legacy", "nudge_bands_reversed", "compaction_stop rejected"),
    ("legacy", "nudge_bands_duplicate", "compaction_stop rejected"),
    ("conversion", "posting_views", "review_posting views"),
    ("conversion", "quota_views", "quota_probe views"),
    ("conversion", "quota_relative", "quota_probe views"),
    ("conversion", "quota_invalid", "quota_probe rejected"),
    ("conversion", "delegate_reserved", "delegate_environment rejected"),
    ("conversion", "delegate_sensitive", "delegate_environment rejected"),
    ("conversion", "afk_invalid", "afk rejected"),
    ("legacy", "tilde_fenced_heavy", "heavy_jobs ambiguous"),
    ("legacy", "fenced_template", "delegation ambiguous"),
    ("legacy", "commented_template", "instruction_check ambiguous"),
    ("legacy", "heavy_past_fence", "heavy_jobs ambiguous"),
    ("legacy", "agents_duplicate_row", "agents views"),
    ("legacy", "snapshot_info_string_close", "agent_snapshot views"),
    ("legacy", "duplicate_reviews", "reviews rejected"),
]
REFUSAL_CLASS = {(folder, name): word for folder, name, word in REFUSALS}


class Conversion(legacy.TemporaryRoot):
    def fixture(self, name, folder="legacy"):
        return (legacy.FIXTURES / folder / (name + ".md")).read_bytes()

    def convert(self, raw, **kwargs):
        build = getattr(settings, "build_conversion", None)
        self.assertIsNotNone(build, "the dark reader cannot yet build conversion bytes")
        return build(raw, TODAY, **kwargs)

    def test_builds_both_files_without_touching_the_root(self):
        raw = self.fixture("template")
        self.host(raw.decode())
        before = sorted(self.root.iterdir())
        with mock.patch.object(settings.dr, "read_data", side_effect=AssertionError("unexpected read")):
            stored, host = self.convert(raw)
        data = settings.check(stored, today=TODAY)
        self.assertEqual(set(data), {"schema", "converted", "delegation", "agents", "reach", "review_posting",
                                     "reviews", "heavy_jobs", "agent_snapshot", "project_progress",
                                     "compaction_stop", "setup_features", "instruction_check"})
        self.assertEqual(data["reviews"]["fix_now_cap"], 7)
        self.assertEqual(data["reach"]["claude"]["codex"], "No (blocked)")
        self.assertEqual(data["heavy_jobs"]["gate"], {"enabled": True, "commands": [["make", "test"]]})
        self.assertEqual(host, b"# Host config\n\n## Machine rules\n\nProse the reader ignores.\n\n" + MARKER)
        self.assertEqual(sorted(self.root.iterdir()), before)
        self.assertEqual((self.root / "host.md").read_bytes(), raw)

    def test_splices_only_moved_markdown_spans(self):
        head = b"# Host\r\n\r\n## Machine rules\r\n<!-- note\r\n## Not a boundary\r\n-->\r\n"
        middle = b"## Assignment matrix\r\n\r\n~~~\r\n## Example\r\n~~~\r\n- Judge: host\r\n\r\n"
        end = b"## Claude Code\r\n\r\nKeep this text."
        raw = (head + b"## Reviews\r\n- Rework limit: 4\r\n\r\n" + middle
               + b"## Project progress\r\n- Project progress: off\r\n" + end)
        stored, host = self.convert(raw)
        self.assertEqual(host, head + MARKER.replace(b"\n", b"\r\n") + b"\r\n" + middle + end)
        self.assertIs(json.loads(stored)["project_progress"]["enabled"], False)

    def test_prose_only_appends_after_one_blank_line(self):
        for ending in (b"", b"\n", b"\n\n"):
            with self.subTest(ending=ending):
                stored, host = self.convert(b"# Host\n\nUnmoved text." + ending)
                self.assertEqual(host, b"# Host\n\nUnmoved text.\n\n" + MARKER)
                self.assertEqual(json.loads(stored)["project_progress"], {"enabled": True})

    def test_refusal_fixtures(self):
        for folder, name, line in REFUSALS:
            with self.subTest(fixture=name):
                raw = self.fixture(name, folder)
                self.host(raw.decode())
                with self.assertRaises(ValueError) as raised:
                    self.convert(raw)
                self.assertIn("not converted: " + line, str(raised.exception).splitlines())
                self.assertEqual((self.root / "host.md").read_bytes(), raw)
                self.assertFalse((self.root / "settings.json").exists())

    def test_size_of_input_and_serialized_area(self):
        for raw in (b"## Heavy jobs\n" + b" " * settings.MAX_BYTES,
                    b"## Heavy jobs\n" + b"- Heavy command: x" + b" y" * 50000 + b"\n"):
            with self.subTest(size=len(raw)), self.assertRaisesRegex(ValueError, "^not converted: heavy_jobs size$"):
                self.convert(raw)

    def test_e6_refuses_a_coinciding_root(self):
        with self.assertRaisesRegex(ValueError, "^not converted: data root inside a repository$"):
            self.convert(b"# Host", coinciding_root=True)

    def test_nudge_bands_survive_conversion_without_enabling_stop(self):
        raw = self.fixture("nudge_bands", "conversion")
        self.host(raw.decode())
        before = legacy.BASE["compaction_bands"].configured()
        self.assertEqual(before, (50, 99))
        stored, host = self.convert(raw)
        self.assertEqual(json.loads(stored)["compaction_stop"], {"nudge_bands": [50, 99]})
        self.assertEqual(host, b"# Host\n\n" + MARKER)
        self.install(stored, host)
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            snap = settings.load(TODAY)
        self.assertEqual(snap.state("compaction_stop"), "settings")
        self.assertEqual(settings.nudge_bands(snap), before)
        self.assertIsNone(settings.compaction_stop(snap))
        self.assertEqual(legacy.BASE["compaction_bands"].configured(), (85, 95))

    def test_converted_nudge_bands_default_on_absent_or_refused_settings(self):
        host = MARKER + b"\n## Compaction stop\nNudge bands: 60 90\n"
        self.host(host.decode())
        cases = (
            ("missing file", None, "missing"),
            ("unreadable", None, "invalid"),
            ("missing area", {}, "missing"),
            ("missing key", {"compaction_stop": {}}, "settings"),
            ("invalid value", {"compaction_stop": {"nudge_bands": [99, 50]}}, "invalid"),
            ("unsupported", {"schema": 2}, "unsupported"),
        )
        for label, extra, expected in cases:
            with self.subTest(case=label), mock.patch.object(settings, "_TEST_JSON_PATH", True):
                if extra is not None:
                    data = {"schema": 1, "converted": TODAY.isoformat(), **extra}
                    self.install(json.dumps(data).encode(), host)
                failure = (mock.patch.object(settings.dr, "read_settings_file", side_effect=PermissionError)
                           if label == "unreadable" else nullcontext())
                with failure:
                    snap = settings.load(TODAY)
                self.assertEqual(snap.state("compaction_stop"), expected)
                self.assertEqual(settings.nudge_bands(snap), (85, 95))

    def test_project_progress_consumer_parity(self):
        for name in ("progress_on", "progress_absent_line", "prose_only"):
            with self.subTest(fixture=name):
                raw = self.fixture(name)
                self.host(raw.decode())
                self.assertIsNotNone(legacy.BASE["project_progress"].config())
                stored, host = self.convert(raw)
                self.assertEqual(json.loads(stored)["project_progress"], {"enabled": True})
                if name == "progress_on":
                    self.assertIn(b"- Task file: tasks.md\n", host)
                self.host(host.decode())
                path = self.root / "settings.json"
                path.write_bytes(stored)
                os.chmod(path, 0o600)
                with mock.patch.object(settings, "_TEST_JSON_PATH", True):
                    snap = settings.load(TODAY)
                self.assertEqual(settings.state("project_progress", snap), "settings")
                self.assertEqual(settings.project_progress(snap), {})

    def fixtures(self):
        for folder in ("legacy", "conversion"):
            for path in sorted((legacy.FIXTURES / folder).glob("*.md")):
                yield folder, path.stem, path.read_bytes()

    def install(self, stored, host):
        self.host(host.decode())
        path = self.root / "settings.json"
        path.write_bytes(stored)
        os.chmod(path, 0o600)
        return path

    def reader_answers(self, *, converted=False):
        with mock.patch.object(settings, "LEGACY_ONLY", not converted):
            views = legacy.LegacyParity.views(self, TODAY)
            snap = settings.load(TODAY, canonical_only=True)
        result = {name: legacy.outcome(new if converted else old) for name, old, new in views}
        result["canonical delegation"] = legacy.outcome(
            (lambda: settings.delegation_canonical(snap)) if converted
            else (lambda: legacy.BASE["e5_mode"].effective(gate_opt_in=True)))
        return result

    @staticmethod
    def expected_converted_answer(name, outcome):
        kind, value = outcome
        if kind != "value":
            return outcome
        # The JSON reader reports provenance separately from the removed Markdown line numbers.
        if name in ("review settings", "routing review settings", "heavy limits"):
            return kind, (value[0], {})
        if name == "load guard reading":
            return kind, (value[0], None)
        if name == "project progress" and value is not None:
            return kind, {}  # The JSON schema stores only enabled.
        if name == "matrix models":
            return kind, [model for model in value if model != "Allowed models (confirmed by user)"]
        return outcome

    def routing_views(self):
        snap = settings.load(TODAY, canonical_only=True)
        return {
            "agent scan inventory": settings.agents(snap, inventory=True),
            "resolver model cells": settings.model_cells(snap),
            "coordinator reach rows": {family: settings.reach(snap, family) for family in settings.FAMILIES},
            "doctor quota inventory": settings.quota_doctor(snap),
        }

    def test_every_convertible_fixture_keeps_its_answers(self):
        from settings_writer import transact

        converted = set()
        # A readable host with no moved sections is the older reader's reference, not a missing file.
        self.host("# Host\n")
        old_defaults = self.reader_answers()
        for word, value in {"fallback": False, "auto-merge": False, "posting": {}, "quota executable": {},
                            "sandbox": None, "heavy gate": (False, []), "load guard": None,
                            "snapshot pause": False, "compaction stop": None,
                            "nudge bands": (85, 95),
                            "instruction check": False, "project progress": {},
                            "delegation gate": {"auto_gate": "off", "delegation_mode": "suggest"}}.items():
            self.assertEqual(old_defaults[word], ("value", value))
        self.assertEqual(old_defaults["afk"], ("raises", ValueError))
        for family in settings.FAMILIES:
            self.assertEqual(old_defaults[f"delegate environment {family}"], ("value", ([], False)))
        for folder, name, raw in self.fixtures():
            with self.subTest(folder=folder, fixture=name):
                self.host(raw.decode())
                before = self.reader_answers()
                original_provenance = legacy.LegacyParity.provenance(self, raw.decode())
                try:
                    preview = transact("convert", day=TODAY)
                except ValueError as error:
                    if settings.has_marker(raw.decode()):
                        # The marker alone makes the install converted (part 4.3), so the writer refuses first.
                        self.assertEqual(str(error), "already converted")
                    else:
                        expected_class = REFUSAL_CLASS.get((folder, name))
                        if expected_class:
                            self.assertIn("not converted: " + expected_class, str(error).splitlines())
                        for line in str(error).splitlines():
                            self.assertRegex(line, r"^not converted: [a-z_]+ (rejected|ambiguous|views|size)$")
                    self.assertEqual((self.root / "host.md").read_bytes(), raw)
                    self.assertFalse((self.root / "settings.json").exists())
                    self.assertEqual(self.reader_answers(), before)
                    continue
                converted.add(name)
                routing = self.routing_views()
                transact("convert", day=TODAY, token=preview.token)
                path = self.root / "settings.json"
                host = (self.root / "host.md").read_bytes()
                self.assertEqual(host, preview.host)
                try:
                    self.assertTrue(settings.has_marker(host.decode()))
                    headings = {line.rstrip() for line in host.decode().splitlines()}
                    self.assertFalse(headings.intersection(h for group in settings.AREAS.values() for h in group))
                    answers = self.reader_answers(converted=True)
                    for view in before:
                        with self.subTest(view=view):
                            self.assertEqual(answers[view], self.expected_converted_answer(view, before[view]))
                    for view, got in self.routing_views().items():
                        with self.subTest(view=view):
                            self.assertEqual(got, routing[view])
                    with mock.patch.object(settings, "_TEST_JSON_PATH", True):
                        snap = settings.load(TODAY)
                    self.assert_matrix_views(raw.decode(), host.decode(), snap)
                    for (area, key), original in original_provenance.items():
                        with self.subTest(provenance=key):
                            expected = "machine settings" if original.startswith("host config line ") else original
                            self.assertEqual(settings.provenance(area, key, snap), expected)
                    self.assertEqual(self.reader_answers(), old_defaults)
                finally:
                    path.unlink()
        expected = {"template", "progress_on", "progress_absent_line", "prose_only", "fix_now_1001",
                    "heavy_commands_65", "afk_retired", "afk_defaults", "quota_inventory", "sandbox",
                    "delegate_valid", "delegate_legacy_state", "nudge_bands", "heavy_unit_test_memory",
                    "limits_low_bounds", "limits_high_bounds", "limits_outside", "limits_absent"}
        self.assertEqual(expected - converted, set())

    def assert_matrix_views(self, original, converted, snap):
        frozen = legacy.BASE["matrix_setup"]
        row = snap.data.get("agents")
        inventory = None
        if row is not None:
            inventory = {family: ({"yes": True, "no": False}.get(entry.get("present"), "unverified"),
                                  entry.get("checked"))
                         for family, entry in row.get("inventory", {}).items()}
        self.assertEqual(frozen.inventory_rows(original), ((row or {}).get("coordinator"), inventory))
        models = [model.strip() for entry in (row or {}).get("inventory", {}).values()
                  if not set(entry.get("allowed_models", "")) <= set("- ")
                  for model in entry["allowed_models"].split(",")]
        # The structural column title cannot match any valid model ID in matrix_setup.show.
        self.assertEqual([pattern for pattern in frozen.allowed_models(original)
                          if pattern != "Allowed models (confirmed by user)"], models)
        summary = ", ".join(f"{family} {entry['state']}" for family, entry in snap.data.get("review_posting", {}).items()
                            if family in ("claude", "codex", "antigravity")) or "not recorded"
        self.assertEqual(frozen.posting_summary(original), summary)
        self.assertEqual(frozen.inventory_rows(converted), (None, None))
        self.assertEqual(frozen.allowed_models(converted), [])
        self.assertEqual(frozen.posting_summary(converted), "not recorded")

    def test_afk_digest_and_ordered_notices(self):
        frozen = legacy.BASE["afk"]
        for name in ("afk_retired", "afk_defaults", "afk_invalid"):
            with self.subTest(fixture=name):
                raw = self.fixture(name, "conversion")
                self.host(raw.decode())
                if name == "afk_invalid":
                    snap = settings.load(TODAY)
                    self.assertEqual(legacy.outcome(frozen.read_settings), legacy.outcome(lambda: settings.afk(snap)))
                    with self.assertRaisesRegex(ValueError, "^not converted: afk rejected$"):
                        self.convert(raw)
                    continue
                old, notices = frozen.read_settings()
                self.assertEqual(len(notices), 2)
                path = self.install(*self.convert(raw))
                try:
                    with mock.patch.object(settings, "_TEST_JSON_PATH", True):
                        new, actual_notices = settings.afk(settings.load(TODAY))
                    self.assertEqual(frozen.digest(new), frozen.digest(old))
                    self.assertEqual(actual_notices, notices)
                finally:
                    path.unlink()

    def test_canonical_values_ignore_runtime_overrides(self):
        raw = self.fixture("template")
        self.host(raw.decode())
        external = self.home / "external.md"
        external.write_text("## Delegation mode\nmanual\n")
        canonical = self.convert(raw)
        with mock.patch.dict(os.environ, {"ORCHESTRATION_HOST_CONFIG": str(external), "FNL_DELEGATION_MODE": "suggest",
                                         "FNL_AUTO_GATE": "off", "FNL_LOAD_GUARD": "off", "FNL_PROGRESS": "off",
                                         "FNL_AGENT_SNAPSHOT": "off", "FNL_QUOTA_PROBE": "off"}):
            self.assertEqual(self.convert(raw), canonical)
            self.install(*canonical)
            with mock.patch.object(settings, "_TEST_JSON_PATH", True):
                snap = settings.load(TODAY)
                self.assertEqual(settings.delegation(snap)["delegation_mode"], "suggest")
                self.assertEqual(settings.delegation(snap)["auto_gate"], "off")
                self.assertEqual(settings.delegation_canonical(snap)["delegation_mode"], "auto")
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            snap = settings.load(TODAY)
            self.assertEqual(settings.delegation(snap)["delegation_mode"], "auto")
            self.assertEqual(settings.delegation(snap)["auto_gate"], "on")

    def test_quota_live_evidence_keeps_unconfirmed_installs_visible(self):
        frozen = legacy.BASE["quota_probe"]
        raw = self.fixture("quota_inventory", "conversion")
        self.host(raw.decode())
        now = datetime.datetime(2026, 12, 8, tzinfo=datetime.timezone.utc)
        with ExitStack() as stack:
            # Isolate evidence's config consumer from the cache and executable checks. No program runs.
            for name, func in {"state_folder": lambda **_: nullcontext(None), "read_cache": lambda *_, **__: {},
                               "read_json": lambda *_: {}, "limit_markers": lambda *_: {},
                               "program_change": lambda *_: None}.items():
                stack.enter_context(mock.patch.object(frozen, name, func, create=True))
            before = frozen.live_evidence(now)
            self.install(*self.convert(raw))
            with mock.patch.object(settings, "_TEST_JSON_PATH", True):
                snap = settings.load(TODAY)
            stack.enter_context(mock.patch.object(frozen, "canonical_config",
                                                  lambda **kwargs: settings.quota_probe(snap, **kwargs)))
            stack.enter_context(mock.patch.object(frozen, "config", lambda: settings.quota_config(snap)))
            after = frozen.live_evidence(now)
        self.assertEqual(before["configs"], after["configs"])
        self.assertEqual(list(before["configs"]), list(after["configs"]))
        self.assertEqual(after["configs"]["claude"], {"configs": {"claudealt": "/synthetic/claude"}})
        self.assertEqual(before["refused"], {"claude", "agy"})
        self.assertEqual(before["refused"], after["refused"])

    def test_doctor_project_tracking_has_no_progress_warning_for_either_on_form(self):
        frozen = legacy.BASE["checkup"]
        baseline = legacy.BASE["project_progress"]
        pp = SimpleNamespace(host_section=baseline.host_section,
                             repository_settings=lambda *_: {},
                             store=SimpleNamespace(settings_state=lambda *_: ("unset", {})))
        with mock.patch.dict(sys.modules, {"project_progress": pp}):
            for name in ("progress_on", "progress_absent_line"):
                with self.subTest(fixture=name):
                    raw = self.fixture(name)
                    stored, host = self.convert(raw)
                    original = frozen.project_tracking(raw.decode(), self.home)
                    self.assertEqual(original, [])
                    self.assertEqual(frozen.project_tracking(host.decode(), self.home), original)
                    self.assertTrue(json.loads(stored)["project_progress"]["enabled"])

    def test_diagnostics_can_only_contain_fixed_words(self):
        cases = list(self.fixtures())
        cases.extend((
            ("synthetic", "size", b"## Heavy jobs\n" + b"large_synthetic_value " * (settings.MAX_BYTES // 22 + 20)),
            ("synthetic", "quota", self.fixture("quota_views", "conversion")),
        ))
        for folder, name, raw in cases:
            with self.subTest(folder=folder, fixture=name):
                self.host(raw.decode())
                with mock.patch.object(settings, "LEGACY_ONLY", True):  # a marker alone would make it converted
                    legacy_snap = settings.load(TODAY)
                for area in settings.AREAS:
                    self.assertIn(settings.state(area, legacy_snap), ("legacy", "none"))
                reported = [area for area in settings.AREAS if area != 'release_flow']
                self.assertEqual(settings.show(legacy_snap),
                                 [f"{area} source={settings.state(area, legacy_snap)}" for area in reported])
                try:
                    stored, host = self.convert(raw)
                except ValueError as error:
                    allowed = {f"not converted: {area} {word}" for area in settings.AREAS
                               for word in ("rejected", "ambiguous", "views", "size")}
                    self.assertTrue(str(error).splitlines())
                    self.assertLessEqual(set(str(error).splitlines()), allowed)
                else:
                    path = self.install(stored, host)
                    try:
                        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
                            snap = settings.load(TODAY)
                        expected = {area: "settings" if area in json.loads(stored) else "missing"
                                    for area in settings.AREAS}
                        self.assertEqual({area: settings.state(area, snap) for area in settings.AREAS}, expected)
                        self.assertEqual(settings.show(snap),
                                         [f"{area} source={expected[area]}" for area in reported]
                                         + [f"settings missing: {area}" for area in reported
                                            if expected[area] == "missing"])
                    finally:
                        path.unlink()

                # With an invalid whole file even the rejected key must stay out of diagnostics.
                invalid = b'{"schema":1,"converted":"2026-12-08","synthetic_path_or_label":"/synthetic/private"}'
                path = self.install(invalid, MARKER)
                try:
                    with mock.patch.object(settings, "_TEST_JSON_PATH", True):
                        snap = settings.load(TODAY)
                    self.assertEqual({settings.state(area, snap) for area in settings.AREAS}, {"invalid"})
                    self.assertEqual(settings.show(snap), [f"{area} source=invalid class=unknown-key"
                                                          for area in reported]
                                     + ["settings invalid: unknown-key"])
                finally:
                    path.unlink()

    def test_project_file_in_home_checkout_is_ignored(self):
        (self.home / ".git").mkdir()
        path = self.install(b'{"schema":1,"converted":"2026-12-08","project_progress":{"enabled":false}}',
                            b"# Host\n")
        with mock.patch.object(settings, "_TEST_JSON_PATH", True), \
                mock.patch.object(settings.dr, "read_settings_file", side_effect=AssertionError("opened")):
            snap = settings.load(TODAY)
            self.assertTrue(snap.coinciding)
            self.assertFalse(snap.converted)
            self.assertEqual(settings.state("project_progress", snap), "none")
            self.assertEqual(settings.project_progress(snap), {})
            self.host(MARKER.decode())
            snap = settings.load(TODAY)
            self.assertTrue(snap.converted)
            self.assertEqual(settings.state("project_progress", snap), "missing")
            self.assertIsNone(settings.project_progress(snap))
        self.assertTrue(path.is_file())

    def malformed_home_identity(self):
        # A .git file that is not a gitdir link: the identity is unknown, never "no repository".
        (self.home / ".git").write_text("not a gitdir\n")
        self.assertEqual(settings.collision(self.root), settings.INDETERMINATE)

    def test_indeterminate_identity_with_surviving_file_reads_every_consent_off(self):
        raw = self.fixture("template")
        self.assertTrue(settings._legacy_instruction_check(raw.decode()))  # host.md alone would reauthorize
        stored, _ = self.convert(raw)
        self.assertTrue(json.loads(stored)["instruction_check"]["enabled"])
        path = self.install(stored, raw)  # the marker is lost, the settings file survives
        self.malformed_home_identity()
        with mock.patch.object(settings, "_TEST_JSON_PATH", True), \
                mock.patch.object(settings.dr, "read_settings_file", side_effect=AssertionError("opened")):
            snap = settings.load(TODAY)
        self.assertEqual(snap.collision, settings.INDETERMINATE)
        self.assertFalse(snap.coinciding)
        self.assertTrue(snap.converted)
        self.assertEqual({settings.state(area, snap) for area in settings.AREAS}, {"invalid"})
        self.assertFalse(settings.instruction_check(snap))
        self.assertIn("settings invalid: identity", settings.show(snap))
        self.assertEqual(path.read_bytes(), stored)

    def test_indeterminate_identity_refuses_conversion_and_feature_writes(self):
        from settings_writer import transact, feature_preview
        raw = self.fixture("template")
        self.host(raw.decode())
        self.malformed_home_identity()
        with self.assertRaisesRegex(ValueError, "^data root identity unknown$"):
            transact("convert", day=TODAY)
        with self.assertRaisesRegex(ValueError, "^data root identity unknown$"):
            feature_preview(settings.dr.consent_root(), "reviews", lambda area: area)
        self.assertEqual((self.root / "host.md").read_bytes(), raw)
        self.assertFalse((self.root / "settings.json").exists())
