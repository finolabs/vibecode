"""The outcome test of docs/specs/decision-matrix.md part G4 item 1.

Every routing answer with no matrix, no match or an invalid source ends in a resolver-owned route (a candidate line,
or the `host-managed` judge line) or an explicit no-route line, never in prose such as "use the strength table" that
names no resolver output. Synthetic hosts and files only.

The cases marked `expectedFailure` record what this version still answers with `no preference: use the strength
table`: state `none` (part E7 replaces it with the default rows once spec pull request 3 lands), a legacy section
with no eligible candidate, and an invalid legacy section. They need a change in `decision_matrix.py resolve_lines`
and `pick_lines` and in `route_pick.py`; when it lands these cases pass, `unittest` reports an unexpected success
and the markers must go.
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


def picked(text, kind="implement", level=2):
    return rp.lines(rp.pick(text, None, level, kind=kind), "claude")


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
        for text, raw in ((BARE, None), (host(["claude: levels 6-7"]), None), (BARE, matrix_file(extra=1))):
            self.assertOwned(resolved(text, raw, "judge", 1), "judge")

    def test_invalid_file_without_a_section(self):
        self.each_row(BARE, matrix_file(extra=1), "invalid")

    def test_newer_file_without_a_section(self):
        self.each_row(BARE, matrix_file(schema=2), "unsupported")

    def test_invalid_file_with_a_usable_section(self):
        self.each_row(host(["claude: levels 1-5", "codex: levels 1-5"]), matrix_file(extra=1), "invalid+section")

    def test_matrix_with_every_candidate_out(self):
        outs = [("dispatch", install, model) for install in ("claude", "codex", "antigravity", "zcode")
                for model in dm.FAM[dm.family_of(install)]["models"]]
        self.each_row(BARE, matrix_file(), "matrix, all out", outs)

    def test_legacy_section_with_no_eligible_line_from_the_picker(self):
        self.assertOwned(picked(host(["claude: levels 4-5"])), "pick legacy no match")

    @unittest.expectedFailure
    def test_no_matrix_and_no_section(self):
        self.each_row(BARE, None, "none")
        self.assertOwned(picked(BARE), "pick none")

    @unittest.expectedFailure
    def test_legacy_section_with_no_eligible_line(self):
        self.each_row(host(["claude: levels 4-5"]), None, "legacy no match")

    @unittest.expectedFailure
    def test_invalid_legacy_section(self):
        self.each_row(host(["claude: levels 6-7"]), None, "legacy invalid")
        self.assertOwned(picked(host(["claude: levels 6-7"])), "pick legacy invalid")


if __name__ == "__main__":
    unittest.main()
