"""The address scan of the Validate workflow, run over a scratch repository."""
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/validate.yml"
AT = "@"  # the scan reads this file too


class AddressScan(unittest.TestCase):
    def scan(self, text):
        step = WORKFLOW.read_text().split("- name: No personal paths or addresses\n        run: |\n")[1].split("      - name:")[0]
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.txt").write_text(text + "\n")
            for args in (["init", "-q"], ["add", "a.txt"]):
                subprocess.run(["git", *args], cwd=folder, check=True)
            return subprocess.run(["bash", "-e", "-c", textwrap.dedent(step)], cwd=folder, capture_output=True, text=True)

    def test_published_and_placeholder_addresses_and_github_remotes_pass(self):
        for text in ("nothing", f"noreply{AT}anthropic.com", f"someone{AT}example.com", f"git{AT}github.com:o/r.git",
                     f"url = ssh://git{AT}github.com/o/r.git", f"`git{AT}github.com:`"):
            with self.subTest(text=text):
                result = self.scan(text)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_other_addresses_and_personal_paths_fail(self):
        for text in (f"a{AT}corp.test", f"digit{AT}github.com:o/r", f"git{AT}github.com.test", f"git{AT}github.com",
                     f"git{AT}github.com:o/r by a{AT}corp.test", "/Users" + "/someone"):
            with self.subTest(text=text):
                result = self.scan(text)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (1, "Personal paths or addresses at:\na.txt:1\n", ""))


if __name__ == "__main__":
    unittest.main()
