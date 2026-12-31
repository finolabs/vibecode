"""The help map lists every shipped script and setup feature, so it cannot drift from the folders."""
import re
import unittest
from pathlib import Path

# select-tests: reads scripts/*
# select-tests: reads skills/*/scripts/*
ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "skills/help/references/map.md"
LOCAL_RELEASE_CHECK = "scripts/drift_check.py"


class HelpMapTest(unittest.TestCase):
    def setUp(self):
        self.text = MAP.read_text(encoding="utf-8")

    def test_every_script_name_is_listed_with_an_existing_path(self):
        scripts = sorted(list((ROOT / "scripts").iterdir()) + [path for folder in (ROOT / "skills").glob("*/scripts") for path in folder.rglob("*")
                          if "__pycache__" not in path.parts])
        names = {path.name for path in scripts if path.is_file() and not path.name.startswith(".")
                 and path != ROOT / LOCAL_RELEASE_CHECK}
        listed = re.findall(r"^\| `((?:scripts|skills/[a-z][a-z-]*/scripts(?:/ui)?)/([^`/]+))` \|", self.text, re.M)
        for path, _ in listed:
            self.assertTrue((ROOT / path).is_file(), f"map lists {path}, which does not exist")
        listed_names = [name for _, name in listed]
        self.assertEqual(sorted(set(listed_names)), sorted(listed_names), "a script name is listed twice")
        self.assertEqual(sorted(names - set(listed_names)), [], "scripts missing from the map")

    def test_local_release_check_stays_in_project_instructions(self):
        self.assertIn(LOCAL_RELEASE_CHECK, (ROOT / "CLAUDE.md").read_text(encoding="utf-8"))
        mentions = [path.relative_to(ROOT) for path in (ROOT / "skills").rglob("*.md")
                    if LOCAL_RELEASE_CHECK in path.read_text(encoding="utf-8")]
        self.assertEqual(mentions, [])

    def test_every_setup_feature_is_listed(self):
        features = sorted(p.stem for p in (ROOT / "skills/setup/references/features").glob("*.md"))
        grant_entries = {"instruction-check": "`/setup allow instruction checks`", "review-posting": "Set up review posting",
                         "output": "`/setup shorten`"}
        missing = [f for f in features if grant_entries.get(f, f"`/setup {f}`") not in self.text]
        self.assertEqual(missing, [], "setup features missing from the map")
        self.assertIn("[Advanced choices](skills/setup.md#advanced-choices)", self.text)
        self.assertIn("## Advanced choices", (MAP.parent / "skills/setup.md").read_text(encoding="utf-8"))

    def test_a_route_answers_which_agent_takes_which_work(self):
        rows = [line for line in self.text.splitlines() if line.startswith("| Which agent takes which work")]
        self.assertEqual(len(rows), 1)
        for needed in ("route_pick.py", "/setup delegation"):
            self.assertIn(needed, rows[0])

    def test_new_skills_are_in_the_skill_table(self):
        for name in ("help", "afk", "shape", "tidy", "review"):
            self.assertRegex(self.text, rf"(?m)^\| `{name}` \|")

    def test_renamed_skills_use_their_new_names(self):
        # autopilot became afk and session-hygiene became tidy; neither keeps an alias (0.4.0).
        for gone in ("autopilot", "session-hygiene", "ask", "brb", "gtg", "pause", "restore-point",
                     "review-gate", "security-review-gate", "ui-review-gate"):
            self.assertNotRegex(self.text, rf"(?m)^\| `{gone}` \|")
        self.assertNotIn("autopilot.py", self.text)


if __name__ == "__main__":
    unittest.main()
