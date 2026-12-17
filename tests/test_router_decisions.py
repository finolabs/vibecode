# select-tests: reads skills/coding-router/
# select-tests: reads rules/AGENTS.md
# select-tests: reads skills/delegate/references/route.md
# select-tests: reads skills/setup/references/core.md
# select-tests: reads skills/setup/references/instructions/contract-template.md
# select-tests: reads skills/setup/references/check.md
# select-tests: reads skills/help/references/
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def description(skill):
    text = (ROOT / "skills" / skill / "SKILL.md").read_text()
    return re.search(r"^description: (.*)$", text, re.M).group(1)


class RouterDecisionsTest(unittest.TestCase):
    def test_router_asks_decisions_instead_of_listing_them(self):
        text = (ROOT / "skills" / "coding-router" / "SKILL.md").read_text()
        self.assertIn("A spec or plan asks the user the decisions the user can settle", text)
        self.assertIn("Enforcer: agent judgment, advisory.", text)


class SkillFiringTest(unittest.TestCase):
    def setUp(self):
        self.router = (ROOT / "skills" / "coding-router" / "SKILL.md").read_text()
        self.rules = (ROOT / "rules" / "AGENTS.md").read_text()

    def test_router_directs_session_naming_at_task_start_and_phase_change(self):
        step1 = self.router.split("## 1.", 1)[1].split("## 2.", 1)[0]
        flat = " ".join(step1.split())
        self.assertIn("name or rename the session in the title format the session-start rules give", flat)
        self.assertIn("phase changes", flat)

    def test_router_invokes_verify_before_claims_and_delegated_acceptance(self):
        flat = " ".join(self.router.split())
        self.assertRegex(flat, r"Invoke `verify` before you report work as done, fixed or passing, and before you accept a delegated run")

    def test_rules_invoke_verify_before_claims_without_naming_the_router(self):
        [line] = [l for l in self.rules.splitlines() if "`verify`" in l]
        self.assertIn("before accepting a delegated run", line)
        self.assertNotIn("coding-router", line)  # survives the routing-off variant
        [claim] = [l for l in self.rules.splitlines() if l.startswith("A report is a claim")]
        for phrase in ("before saying work is done, fixed or passing", "run the targeted tests yourself",
                       "read the output", "BLOCKED, not PASS", "use the delegate's run and matching receipt",
                       "your own work in `suggest`, in `manual` or under an exception in `auto`"):
            self.assertIn(phrase, claim)
        self.assertNotIn("coding-router", claim)

    def test_auto_role_survives_every_instruction_entry_point(self):
        places = ("rules/AGENTS.md", "skills/coding-router/SKILL.md", "skills/delegate/references/route.md",
                  "skills/setup/references/instructions/contract-template.md", "skills/setup/references/core.md")
        requirements = (
            r"builds context",
            r"writes specs(?: and ordinary Markdown \(including plans and tasks\)|, plans, tasks and ordinary Markdown)",
            r"routes",
            r"accepts",
            r"Delegate long documents, (?:code|implementation), tests",
            r"reviews",
            r"fixes",
            r"audio",
            r"video",
            r"HTML",
            r"two calls per turn",
            r"one existing file",
            r"plain `cp`(?:/| or )`mv`",
            r"no usable agent",
            r"one task",
        )
        for name in places:
            content = " ".join((ROOT / name).read_text().split())
            for phrase in requirements:
                with self.subTest(file=name, phrase=phrase):
                    self.assertRegex(content, phrase)

    def test_typed_quota_exception_survives_every_instruction_entry_point(self):
        places = (
            "rules/AGENTS.md", "skills/coding-router/SKILL.md", "skills/delegate/references/route.md",
            "skills/setup/references/instructions/contract-template.md", "skills/setup/references/core.md",
            "skills/setup/references/check.md", "skills/help/references/skills/delegate.md",
            "skills/help/references/skills/coding-router.md",
        )
        for name in places:
            with self.subTest(file=name):
                content = " ".join((ROOT / name).read_text().split())
                self.assertIn("a typed `/delegate` is the owner's quota exception", content)
                self.assertIn("the install they allow that turn", content)

    def test_router_names_the_media_trigger_and_limits_the_exception(self):
        trigger = description("coding-router")
        self.assertLessEqual(len(trigger), 320)
        for phrase in ("coordinating sessions", "producing or editing", "office documents", "audio", "video", "HTML"):
            self.assertIn(phrase, trigger)
        core = self.router.split("## 1.", 1)[1].split("## 2.", 1)[0]
        for phrase in ("one task in that turn only", "`needs-context`, `brief-costs-more` and `hard-grade`",
                       "`/delegate host <task>`", '`delegate` "Keep or hand off"', 'In `suggest` or `manual`'):
            self.assertIn(phrase, core)
        self.assertNotIn("../delegate/", core)

    def test_rules_carry_the_title_format_so_a_rename_needs_no_skill_load(self):
        [line] = [l for l in self.rules.splitlines() if l.startswith("Name this session")]
        for phrase in ("`<emoji> <project> <scope>: <activity>`", "`/rename <title>`", "session-title tool",
                       "after every compaction", "advisory: no hook renames", "in its first turn, whatever the task",
                       "a title the app made from the first prompt does not count", "session-start tool, its `title`"):
            self.assertIn(phrase, line)
        self.assertNotIn("Invoke `tidy`", self.rules)

    def test_verify_description_leads_with_the_words_users_type(self):
        text = description("verify")
        self.assertLessEqual(len(text), 1024)
        head = text[:300]
        for phrase in ('"is it done?"', '"did the tests pass?"', '"is it ready to merge?"', "done, fixed or passing"):
            self.assertIn(phrase, head)

    def test_verify_has_a_trigger_eval_for_a_typed_question(self):
        folder = ROOT / "evals" / "trigger-verify-done-question"
        self.assertIn("verify", (folder / "graders" / "skill-fired.md").read_text())
        self.assertIn("tags: [trigger]", (folder / "prompt.md").read_text())


if __name__ == "__main__":
    unittest.main()
