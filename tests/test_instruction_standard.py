"""Pins the package 11 wording: limits, the checklist ids, the separate judge consent."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"


def text(*parts):
    return SKILLS.joinpath(*parts).read_text()


class InstructionStandardTests(unittest.TestCase):
    def test_hosts_reference_states_limits_and_mechanics(self):
        hosts = text("setup", "references", "instructions", "hosts.md")
        for needle in ("32 KiB", "24,000 bytes", "20,000 tokens", "2.1.277", "`trigger`",
                       "Superseded by the Antigravity CLI", "learn.chatgpt.com"):
            self.assertIn(needle, hosts)
        self.assertNotIn("](https://developers.openai.com", hosts)

    def test_skill_states_standard_thresholds_and_enforcer(self):
        skill = text("setup", "references", "instructions", "procedure.md")
        self.assertIn("## 3. The standard", skill)
        self.assertIn("150 lines", skill)
        self.assertIn("200 lines", skill)
        self.assertIn("advisory", skill)

    def test_explicit_yes_step_is_labelled_advisory(self):
        procedure = text("setup", "references", "instructions", "procedure.md")
        step = next(line for line in procedure.splitlines() if line.startswith("3. ") and "Ask for each file" in line)
        self.assertIn("**Advisory (agent judgment):**", step)
        self.assertIn("explicit yes", step)
        hosts = text("setup", "references", "instructions", "hosts.md")
        self.assertIn("ignores `CODEX_HOME`", hosts)
        self.assertIn("account-derived", hosts)

    def test_check_lists_exactly_twenty_one_items_with_types(self):
        check = text("setup", "references", "check.md")
        rows = re.findall(r"^\| (I\d+) \| [^|]+ \| ([SJ]) \|", check, re.M)
        self.assertEqual([r[0] for r in rows], ["I%d" % n for n in range(1, 22)])
        self.assertEqual({r[1] for r in rows}, {"S", "J"})

    def test_repository_handovers_share_the_advisory_stop_procedure(self):
        stop = "save-handover.md#make-the-repository-safe-to-take-over"
        for name in ("handover.md", "handoff-all.md", "takeover.md"):
            self.assertIn(stop, text("tidy", "references", name))
        save = text("tidy", "references", "save-handover.md")
        for phrase in ("advisory (agent judgment)", "Stop the coordinating loop",
                       "Never stop a run or session you did not start", "Record what was still running"):
            self.assertIn(phrase, save)
        take = text("tidy", "references", "takeover.md")
        self.assertIn("Treat the recorded safe-to-take-over line", take)
        self.assertIn("Use it only when the ledger, git and run artifacts agree.", take)
        check = text("setup", "references", "check.md")
        self.assertIn("by its session ID on the recorded host and install. Titles can change.", check)

    def test_judge_order_and_separate_consent(self):
        check = text("setup", "references", "check.md")
        self.assertIn("1. **Judge.**", check)
        self.assertIn("2. **Agent.**", check)
        self.assertIn("Instruction check: on", check)
        judge = text("setup", "references", "features", "instruction-check.md")
        self.assertIn("separate question", judge)
        self.assertIn("does not follow from any other answer", judge)
        template = text("delegate", "references", "host-template.md")
        self.assertNotIn("Instruction check:", template)
        self.assertIn("instruction check", template)

    def test_route_judgment_exception_is_scoped(self):
        judgment = text("delegate", "references", "route-judgment.md")
        self.assertIn("Never send code, secrets, personal data or customer records.", judgment)
        self.assertIn("`Instruction check: on`", judgment)
        self.assertIn("never as part of a routing question", judgment)


if __name__ == "__main__":
    unittest.main()
