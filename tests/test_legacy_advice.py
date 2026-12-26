"""Recent run blocks for named installs on unconverted settings."""
import unittest

from tests.decision_matrix_fixture import dm, host, resolver_advice


class LegacyAdviceTest(unittest.TestCase):
    def test_named_install_bypasses_recent_blocks_only_on_advice_rows(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5; roles advisor", "antigravity: levels 1-5"])
        for cause in sorted(dm.BLOCK_CAUSES):
            quota = [f"{dm.RECORDED_BLOCK} antigravity {cause}"]
            for row in ("advisor", "advisor.goal", "advisor.choose", "committee"):
                with self.subTest(row=row, cause=cause):
                    entries, drops, lines = resolver_advice(text, row, 3, named="antigravity", quota=quota)
                    self.assertIn("source=legacy ", lines[0])
                    if row == "committee":
                        self.assertNotIn("antigravity", [entry[0] for entry in entries])
                        self.assertIn(["antigravity", f"recent run blocked ({cause})"], drops)
                    else:
                        self.assertEqual(entries[0][0], "antigravity")
