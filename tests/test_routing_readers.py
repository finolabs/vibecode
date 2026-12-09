"""Reader tests of docs/specs/decision-matrix.md part G2 for the routing consumers moved onto the resolver in spec pull
request 2: `route_pick.py pick` and the `run_choice.py` wrappers (synthetic hosts only)."""
import contextlib
import io
import json
import unittest
from datetime import date
from unittest import mock

from tests.decision_matrix_fixture import host, machine, reach, rc, reading, rp

dm = rp.dm  # the module the consumers import (the fixture's `dm` is a separate load of the same file)

TODAY = date(2026, 12, 9)


def printed(text, kind="implement", level=3, **kwargs):
    return rp.lines(rp.pick(text, kwargs.pop("work_type", None), level, kind=kind, **kwargs), "claude")


class ResolverIsTheAuthority(unittest.TestCase):
    def test_pick_calls_the_resolver(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5"])
        with mock.patch.object(dm, "legacy_pick", wraps=dm.legacy_pick) as spy:
            found = rp.pick(text, None, 3, kind="code-review", author="claude", author_model="claude-sonnet-5-5")
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(spy.call_args.args[4], {"claude": "claude-sonnet-5-5"})
        self.assertEqual([agent for agent, _ in found.survivors], ["codex"])

    def test_run_choice_wrappers_are_the_resolvers(self):
        self.assertIs(rc.choice, dm.legacy_choice)
        self.assertIs(rc.cell, dm.legacy_cell)
        self.assertIs(rc.install_labels, dm.install_labels)
        self.assertIs(rp.install_labels, dm.install_labels)
        text = host(["claude: levels 1-5", "antigravity: levels 1-5; model gemini-4-neon"])
        with mock.patch.object(dm, "legacy_runs", wraps=dm.legacy_runs) as spy:
            runs = rc.runs(text, [], "code-review", 3)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual([(r.agent, r.pool) for r in runs], [("claude", None), ("antigravity", "gemini")])
        self.assertEqual(rp.MATRIX["implement"]["claude"][3], ("claude-sonnet-5-5", "medium"))

    def test_row_keys_are_aliases_of_the_old_words(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5"])
        self.assertEqual(printed(text, "review.code"), printed(text, "code-review"))
        self.assertEqual(printed(text, "implement.fix"), printed(text, "implement"))
        self.assertEqual(printed(text, "implement", shape="migrate"), printed(text, "implement"))
        self.assertEqual(printed(text, "advisor.goal"), printed(text, "navigator"))
        with self.assertRaises(ValueError):
            rp.pick(text, None, 3, kind="review.code", shape="fix")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            rp.main(["pick", "--kind", "review.code", "--shape", "fix", "--level", "3"])


class SourceStates(unittest.TestCase):
    def test_none_is_no_preference(self):
        self.assertEqual(printed(machine() + reach()), [rp.NO_PREFERENCE])

    def test_legacy(self):
        text = host(["codex: levels 1-5", "claude: levels 1-5"])
        lines = printed(text)
        self.assertEqual(lines[0].split()[:3], ["codex", "gpt-6.2-sol", "effort=medium"])
        self.assertTrue(lines[1].endswith(" self"))

    def test_invalid_section(self):
        self.assertEqual(printed(host(["claude: levels 6-7"])), [rp.NO_PREFERENCE, "matrix invalid"])

    def test_valid_section_with_no_survivor(self):
        text = host(["claude: levels 4-5"])
        self.assertEqual(printed(text, level=2), [rp.NO_SURVIVORS, "drop claude: level 2 outside 4-5"])


class IneligibleCandidates(unittest.TestCase):
    def test_below_level_floor_and_unavailable_pins_take_the_table(self):
        text = host(["claude: levels 1-5; model claude-fable-5-2", "codex: levels 1-5; model gpt-6-sol"])
        lines = printed(text)
        self.assertIn("claude claude-sonnet-5-5 effort=medium why=below-level-pin,matrix-implement-3,level-3", lines[0])
        self.assertIn("codex gpt-6.2-sol effort=medium why=excluded-pin,matrix-implement-3,level-3", lines[1])

    def test_out_of_quota_and_one_install_per_family(self):
        text = host(["claude: levels 1-5", "claudealt: levels 1-5", "codex: levels 1-5"])
        lines = printed(text, quota_lines=[reading("codex", "default", five=0)])
        self.assertEqual(lines, ["claude claude-sonnet-5-5 effort=medium why=matrix-implement-3,level-3 self",
                                 "drop claudealt: earlier eligible install of the same family",
                                 "drop codex: out of quota"])


class ReviewHolderEveryLevel(unittest.TestCase):
    """AC4 (decision B14): a review role holder whose implementation levels are 3-5 is offered for level-1 and level-2
    reviews once the matrix is confirmed; the legacy reader keeps today's line levels (part J3)."""

    def test_holder_reviews_levels_one_and_two(self):
        text = host(["claude: levels 1-5", "codex: levels 3-5; roles code-review"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        source = dm.source_state(text, json.dumps(data).encode(), TODAY)
        self.assertEqual(source.state, "matrix")
        for level in (1, 2):
            ctx = dm.Context(text, data, "matrix", "claude", [], authors={"claude": "claude-sonnet-5-5"})
            lines = dm.resolve_lines(ctx, source, "review.code", level)
            with self.subTest(level=level):
                self.assertTrue(lines[1].startswith("codex gpt-6.1-terra effort=medium "), lines)
            self.assertIn("drop codex: level %d outside 3-5" % level, printed(text, "code-review", level))


if __name__ == "__main__":
    unittest.main()
