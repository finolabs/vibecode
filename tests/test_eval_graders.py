import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class EvalGraderFormat(unittest.TestCase):
    def test_every_grader_opens_with_front_matter_on_its_own_line(self):
        graders = sorted((ROOT / "evals").glob("*/graders/*.md"))
        self.assertTrue(graders)
        bad = [str(p.relative_to(ROOT)) for p in graders
               if not p.read_text(encoding="utf-8").startswith("---\n")]
        self.assertEqual(bad, [])

    def test_each_case_yaml_has_one_document(self):
        cases = sorted((ROOT / "evals").glob("*/case.yaml"))
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(case=case.relative_to(ROOT)):
                lines = [line for line in case.read_text(encoding="utf-8-sig").splitlines()
                         if line.strip() and not line.lstrip().startswith("#") and not line.startswith("%")]
                self.assertTrue(lines)
                # A column-zero document marker after the first content or start marker starts another document.
                self.assertFalse(any(re.match(r"^---(?:[ \t]|$)", line) for line in lines[1:]),
                                 "case.yaml contains a second document")


if __name__ == "__main__":
    unittest.main()
