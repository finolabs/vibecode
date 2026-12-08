"""Dark-reader conversion proofs (settings-file.md parts 8.1 and 8.3)."""
import datetime
import json
import os
from unittest import mock

from tests import test_settings_parity as legacy

settings = legacy.settings
TODAY = datetime.date(2026, 12, 8)
MARKER = (b"## Machine settings\n\nConverted on 2026-12-08: machine-read settings live in settings.json beside "
          b"this file; this file keeps prose only.\n")

REFUSALS = [
    ("conversion", "heavy_fenced", "heavy_jobs ambiguous"),
    ("conversion", "heavy_span", "heavy_jobs ambiguous"),
    ("conversion", "heavy_prose", "heavy_jobs ambiguous"),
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
