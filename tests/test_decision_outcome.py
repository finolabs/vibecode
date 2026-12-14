"""The outcome test of docs/specs/decision-matrix.md part G4 item 1.

Every routing answer with no matrix, no match or an invalid source ends in a resolver-owned route (a candidate line,
or the `host-managed` judge line) or an explicit no-route line, never in prose such as "use the strength table" that
names no resolver output. Synthetic hosts and files only.

State `none` answers from the default rows (part E7), a legacy section with no eligible line says `no eligible
candidate`, and an unusable legacy section prints the one no-route line `matrix invalid; no route, run /setup
delegation`.
"""
import json
import unittest
from datetime import date

from tests.decision_matrix_fixture import host, machine, reach, rp

dm = rp.dm
TODAY = date(2026, 12, 9)
BARE = machine() + reach()
ROWS = [row for row in dm.ROWS if row != "judge"]
NO_ROUTE = ("no eligible candidate", "no eligible runner", "committee unavailable: one family",
            "matrix written by a newer version; update the plugin")  # part E7: no route without a section


def matrix_file(**change):
    def cand(install, model, effort):
        return {"install": install, "model": model, "effort": effort}
    data = {"schema": 1, "consent": "2026-12-07", "source": {"legacy_digest": None, "converted": None},
            "installs": {"claude": {"levels": [1, 5]}, "codex": {"levels": [1, 5]}},
            "rows": {"implement.fix": {
                "1-4": [cand("claude", "claude-sonnet-5-5", "medium"), cand("codex", "gpt-6.2-sol", "medium")],
                "5": {"plan": True, "run": [cand("claude", "claude-opus-5-5", "high"),
                                            cand("codex", "gpt-6.2-astra", "medium")]}}}}
    data.update(change)
    return json.dumps(data).encode()


def resolved(text, raw, row, level=2, outs=()):
    source = dm.source_state(text, raw, TODAY)
    ctx = dm.Context(text, source.data, source.state, "claude", [], None, None, None, None, False, list(outs))
    return dm.resolve_lines(ctx, source, row, level)


def picked(text, kind="implement", level=2, raw=None):
    source = dm.source_state(text, raw, TODAY)
    return rp.lines(rp.pick(text, None, level, kind=kind, source=source), "claude")


class Outcome(unittest.TestCase):
    def assertOwned(self, lines, case):
        """A candidate line, the judge's `host-managed` line, or an explicit no-route line; never prose."""
        self.assertFalse(any("strength table" in line for line in lines), f"{case}: {lines}")
        body = [line for line in lines if not line.startswith(("runnable ", "configured ", "drop "))]
        owned = (any(" effort=" in line for line in body) or any(line.startswith(NO_ROUTE) for line in body)
                 or any("no route" in line for line in body) or lines[0].startswith("host-managed "))
        self.assertTrue(owned, f"{case}: {lines}")

    def each_row(self, text, raw, case, outs=()):
        for row in ROWS:
            with self.subTest(case=case, row=row):
                self.assertOwned(resolved(text, raw, row, outs=outs), f"{case} {row}")

    def test_the_judge_is_host_managed_in_every_state(self):
        legacy = host(["claude: levels 1-5", "codex: levels 1-5"])
        for text, raw, state in ((BARE, None, "none"), (legacy, None, "legacy"),
                                 (legacy, matrix_file(), "legacy-newer"), (BARE, matrix_file(), "matrix"),
                                 (BARE, matrix_file(extra=1), "invalid"),
                                 (BARE, matrix_file(schema=2), "unsupported")):
            with self.subTest(state=state):
                self.assertEqual(resolved(text, raw, "judge", 1), [
                    f"host-managed source={state} judge: the host's small model sets the model and effort"])

    def test_invalid_file_without_a_section(self):
        self.each_row(BARE, matrix_file(extra=1), "invalid")

    def test_newer_file_without_a_section(self):
        self.each_row(BARE, matrix_file(schema=2), "unsupported")

    def test_invalid_file_with_a_usable_section(self):
        self.each_row(host(["claude: levels 1-5", "codex: levels 1-5"]), matrix_file(extra=1), "invalid+section")

    def test_stale_and_newer_files_with_a_usable_section(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5"])
        self.each_row(text, matrix_file(), "legacy-newer")
        self.each_row(text, matrix_file(schema=2), "unsupported+section")

    def test_matrix_with_every_candidate_out(self):
        outs = [("dispatch", install, model) for install in ("claude", "codex", "antigravity", "zcode")
                for model in dm.FAM[dm.family_of(install)]["models"]]
        self.each_row(BARE, matrix_file(), "matrix, all out", outs)

    def test_legacy_section_with_no_eligible_line_from_the_picker(self):
        self.assertOwned(picked(host(["claude: levels 4-5"])), "pick legacy no match")

    def test_no_matrix_and_no_section(self):
        self.each_row(BARE, None, "none")
        self.assertOwned(picked(BARE), "pick none")

    def test_legacy_section_with_no_eligible_line(self):
        self.each_row(host(["claude: levels 4-5"]), None, "legacy no match")

    def test_invalid_legacy_section(self):
        self.each_row(host(["claude: levels 6-7"]), None, "legacy invalid")
        self.assertOwned(picked(host(["claude: levels 6-7"])), "pick legacy invalid")


    def test_picker_uses_the_resolver_source_and_drops_at_the_boundary(self):
        legacy = host(["claude: levels 1-5", "codex: levels 1-5"])
        data = json.loads(matrix_file())
        data["rows"]["implement.fix"]["1-4"] = [
            {"install": "claude", "model": "claude-fable-5-2", "effort": "medium"},
            {"install": "codex", "model": "gpt-6.2-sol", "effort": "medium"}]
        confirmed = json.dumps(data).encode()
        for text, raw, expected_source, first in (
                (BARE, None, "none", None),
                (legacy, None, "legacy", "claude"),
                (legacy, confirmed, "legacy-newer", "claude"),
                (legacy, matrix_file(extra=1), "invalid", "claude"),
                (legacy, matrix_file(schema=2), "unsupported", "claude"),
                (BARE, confirmed, "matrix", "codex"),
                (BARE, matrix_file(extra=1), "invalid", None),
                (BARE, matrix_file(schema=2), "unsupported", None)):
            with self.subTest(source=expected_source, legacy=text == legacy):
                source = dm.source_state(text, raw, TODAY)
                self.assertEqual(source.state, expected_source)
                lines = picked(text, "implement.fix", raw=raw)
                self.assertOwned(lines, expected_source)
                if source.note and not source.legacy and expected_source in ("invalid", "unsupported"):
                    self.assertEqual(lines, [source.note])
                else:
                    answer = resolved(text, raw, "implement.fix")
                    first_tuple = next(line.split()[:3] for line in answer if " effort=" in line)
                    self.assertEqual(lines[0].split()[:3], first_tuple)
                    if first:
                        self.assertEqual(first_tuple[0], first)
                if expected_source == "matrix":
                    self.assertIn("drop claude: below level floor", lines)


if __name__ == "__main__":
    unittest.main()
