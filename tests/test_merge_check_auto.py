"""Tests for skills/review-gate/scripts/merge_check.py: --auto-merge."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.merge_check_fixture import HEAD, OLD, fam, mc, pr, reviewed


class AutoMergeFlagTest(unittest.TestCase):
    """--auto-merge: AUTO-MERGE OK only on MERGE OK with the setting on; blocked keeps its own answer."""

    def main(self, data, *extra, setting=("on", "project"), receipt=None,
             families=fam("claude", posted={"codex"}),
             compare=lambda repo, base, head: ([{"filename": "x.py", "status": "modified"}], OLD)):
        data = dict(data, baseRefOid=OLD)
        out = __import__("io").StringIO()
        with patch.object(mc, "gh", return_value=json.dumps(data)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", return_value=True), \
                patch.object(mc, "local_receipt", lambda head, repo: receipt), \
                patch.object(mc, "auto_merge_setting", return_value=setting) as effective, \
                patch.object(mc, "compare", side_effect=compare), \
                patch.object(mc, "required_kinds", return_value=({"code", "security"}, [])), \
                patch.object(mc, "independent_families", return_value=families), \
                patch.object(mc, "away_receipt", return_value=False) as away, \
                patch("sys.stdout", out):
            code = mc.main(["7", "--repo", "acme/demo", *extra])
        return code, out.getvalue(), effective

    def test_on_prints_auto_merge_ok_and_off_asks_the_owner(self):
        code, out, effective = self.main(pr(), "--auto-merge")
        self.assertEqual(code, 0, out)
        self.assertIn("MERGE OK", out)
        self.assertIn("auto-merge: on (project)", out)
        self.assertTrue(out.rstrip().endswith("AUTO-MERGE OK: merge pinned to the head above without asking"), out)
        effective.assert_called_once_with("acme/demo")
        code, out, _ = self.main(pr(), "--auto-merge", setting=("off", "user"))
        self.assertEqual(code, 1, out)
        self.assertIn("auto-merge: off (user)", out)
        self.assertTrue(out.rstrip().endswith("AUTO-MERGE NO: ask the owner"), out)

    def test_blocked_check_keeps_its_answer_and_never_reads_the_setting(self):
        code, out, effective = self.main(pr(comments=[]), "--auto-merge")
        self.assertEqual(code, 1, out)
        self.assertIn("MERGE BLOCKED", out)
        self.assertNotIn("AUTO-MERGE", out)
        effective.assert_not_called()

    def test_without_the_flag_nothing_changes(self):
        code, out, effective = self.main(pr())
        self.assertEqual(code, 0, out)
        self.assertNotIn("auto-merge", out.lower())
        effective.assert_not_called()

    def test_a_local_receipt_never_replaces_hosted_checks(self):
        red = pr(checks=[{"name": "validate", "conclusion": "FAILURE"}])
        self.assertEqual(self.main(red, receipt=(True, "match"))[0], 0)  # the ordinary check takes the receipt
        for checks in ([{"name": "validate", "conclusion": "FAILURE"}], []):
            with self.subTest(checks=checks):
                code, out, effective = self.main(pr(checks=checks), "--auto-merge", receipt=(True, "match"))
                self.assertEqual(code, 1, out)
                self.assertIn("MERGE BLOCKED", out)
                self.assertNotIn("local receipt", out)
                effective.assert_not_called()

    def test_an_incomplete_file_list_is_unknown(self):
        def fails(repo, base, head):
            raise mc.Unknown("the compare API did not list every changed file")
        code, out, effective = self.main(pr(), "--auto-merge", compare=fails)
        self.assertEqual(code, 2, out)
        self.assertIn("UNKNOWN auto-merge needs every changed file listed", out)
        self.assertNotIn("MERGE OK", out)
        effective.assert_not_called()
        self.assertEqual(self.main(pr(), compare=fails)[0], 0)  # the ordinary check keeps code + security

    def test_the_checked_head_is_the_one_the_merge_pins_and_a_moved_head_blocks(self):
        code, out, _ = self.main(pr(), "--auto-merge")
        self.assertEqual(code, 0, out)
        printed = [line.split()[1] for line in out.splitlines() if line.startswith("head ")]
        self.assertEqual(printed, [HEAD])  # the full SHA step 2 passes to --match-head-commit
        procedure = (Path(__file__).resolve().parents[1] / "skills/review-gate/references/merge-check.md").read_text()
        self.assertIn("gh pr merge <number> --merge --match-head-commit <the head it printed>", procedure)
        moved = dict(pr(), headRefOid="c" * 40)  # a push after the reviews: their markers name the old head
        code, out, effective = self.main(moved, "--auto-merge")
        self.assertEqual(code, 1, out)
        self.assertIn("MERGE BLOCKED", out)
        self.assertNotIn("AUTO-MERGE", out)
        effective.assert_not_called()

    def test_the_chat_notice_repeats_every_stop_due_line(self):
        procedure = (Path(__file__).resolve().parents[1] / "skills/review-gate/references/merge-check.md").read_text()
        step = next(line for line in procedure.splitlines() if line.startswith("3. Run ") and "auto_merge.py record" in line)
        self.assertIn("prints the one line to post in chat. Post it as one line that also repeats the text of every "
                      "`stop due` line the check printed, one per stopped kind.", step)

    def test_skipped_or_neutral_checks_alone_never_auto_merge(self):
        for checks in ([{"name": "validate", "conclusion": "SKIPPED"}],
                       [{"name": "validate", "conclusion": "SKIPPED"}, {"name": "lint", "conclusion": "NEUTRAL"}]):
            with self.subTest(checks=checks):
                self.assertEqual(self.main(pr(checks=checks))[0], 0)  # the ordinary check keeps accepting them
                code, out, effective = self.main(pr(checks=checks), "--auto-merge")
                self.assertEqual(code, 1, out)
                self.assertIn("no check succeeded", out)
                effective.assert_not_called()
        mixed = [{"name": "validate", "conclusion": "SUCCESS"}, {"name": "docs", "conclusion": "SKIPPED"}]
        self.assertEqual(self.main(pr(checks=mixed), "--auto-merge")[0], 0)

    def test_auto_merge_checks_independence_without_the_flag(self):
        same = fam("claude", posted={"codex", "claude"})
        code, out, effective = self.main(pr(comments=reviewed("codex", "claude")), "--auto-merge", families=same)
        self.assertEqual(code, 1, out)
        self.assertIn("BLOCK independent security review: same family", out)
        effective.assert_not_called()
        self.assertEqual(self.main(pr(comments=reviewed("codex", "claude")), families=same)[0], 0)  # not asked
        code, out, effective = self.main(pr(), "--auto-merge", families=None)
        self.assertNotEqual(code, 0, out)  # unknown families never pass
        effective.assert_not_called()

    def test_refuses_with_kinds_lane_and_ci_context(self):
        for extra in (["--kinds"], ["--lane"], ["--ci-context", "merge-check"]):
            self.assertEqual(self.main(pr(), "--auto-merge", *extra)[0], 2, extra)


if __name__ == "__main__":
    unittest.main()
