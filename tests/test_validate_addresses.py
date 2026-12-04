"""The address scan of the Validate workflow, run over a scratch repository."""
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/validate.yml"
AT = "@"  # the scan reads this file too


class AddressScan(unittest.TestCase):
    def scan(self, text, broken=None):
        step = WORKFLOW.read_text().split("- name: No personal paths or addresses\n        run: |\n")[1].split("      - name:")[0]
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.txt").write_text(text + "\n")
            for args in (["init", "-q"], ["add", "a.txt"]):
                subprocess.run(["git", *args], cwd=folder, check=True)
            path = os.environ["PATH"]
            if broken:
                (Path(folder) / "bin").mkdir()
                (Path(folder) / "bin" / broken).write_text("#!/bin/sh\nexit 2\n")
                (Path(folder) / "bin" / broken).chmod(0o700)
                path = f"{folder}/bin:{path}"
            return subprocess.run(["bash", "-e", "-c", textwrap.dedent(step)], cwd=folder, capture_output=True, text=True,
                                  env={"PATH": path, "HOME": folder})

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

    def test_a_filter_that_fails_fails_the_step(self):
        for tool in ("sed", "grep", "cut"):
            with self.subTest(tool=tool):
                self.assertNotEqual(self.scan(f"a{AT}corp.test", broken=tool).returncode, 0)


if __name__ == "__main__":
    unittest.main()
