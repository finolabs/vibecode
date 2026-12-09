"""review_brief.py: the generated review brief (docs/specs/review-scope.md part E)."""

import contextlib
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.merge_check_fixture import FAKE_GH, HEAD, OLD, Posted, comment, marker, pr

SCRIPT = Path(__file__).resolve().parent.parent / "skills/review-gate/scripts/review_brief.py"
spec = importlib.util.spec_from_file_location("review_brief", SCRIPT)
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)
mc = rb.mc

MERGE_BASE = "c" * 40
CODE_FILE = "skills/demo/scripts/tool.py"


def compare(names, changes=10):
    return {"merge_base_commit": {"sha": MERGE_BASE},
            "files": [{"filename": name, "status": "modified", "changes": changes} for name in names],
            "commits": [{"sha": "1" * 40, "commit": {"message": "Add the tool\n\nbody"}},
                        {"sha": "2" * 40, "commit": {"message": "Fix the tool"}}]}


def families(authors=("claude",), posted=("codex",)):
    reviews = Posted(posted)
    return {"authors": tuple(authors), "ranks": {}, "posted": set(posted), "reviews": reviews,
            "reviews_at": lambda head: reviews}


def approved(*kinds, family="codex", head=HEAD):
    return [comment(marker(kind, "APPROVE", head) + f"\nReviewer: {family} model=synthetic\nreport") for kind in kinds]


class BriefTest(unittest.TestCase):
    def run_brief(self, names, kinds, comments=(), fams=None, host="", carry=None, changes=10, data=None, head=HEAD):
        data = data or pr(comments=list(comments))
        answers = {"pr": json.dumps(data), "api": json.dumps(compare(names, changes))}
        out = io.StringIO()
        with patch.object(mc, "gh", side_effect=lambda *args: answers[args[0]]), \
             patch.object(mc, "adoption_at", return_value=(False, False)), \
             patch.object(mc, "permission", return_value=True), \
             patch.object(mc, "tree_modes", return_value={name: "100644" for name in names}), \
             patch.object(mc, "independent_families", return_value=fams if fams is not None else families()), \
             patch.object(mc, "carry_heads", return_value=carry or ([HEAD], None)), \
             patch.object(rb, "host_text", return_value=host), \
             contextlib.redirect_stdout(out):
            code = rb.main(["7", "--repo", "acme/demo", "--kind", kinds, "--head", head])
        return code, out.getvalue()

    def test_kind_not_required(self):
        code, text = self.run_brief([CODE_FILE], "ui")
        self.assertIn("- ui: not needed: not in the required set", text)
        self.assertEqual(code, 1)
        self.assertNotIn("## Budget", text)

    def test_mixed_pull_request(self):
        code, text = self.run_brief([CODE_FILE, "docs/guide.md"], "code,docs")
        self.assertIn("- docs: covered by code", text)
        self.assertIn("- code: needed: no counted verdict for this head", text)
        self.assertEqual(code, 0)
        self.assertIn(f"- {CODE_FILE}", text)
        self.assertIn("Scope: whole (round 1)", text)
        self.assertIn("- 111111111111 Add the tool", text)

    def test_independent_approval_at_this_head(self):
        code, text = self.run_brief([CODE_FILE], "code,security", approved("code", "security"))
        self.assertIn(f"- code: not needed: approved at {HEAD[:12]}", text)
        self.assertIn(f"- security: not needed: approved at {HEAD[:12]}", text)
        self.assertEqual(code, 1)

    def test_approval_carried_over_a_base_merge(self):
        code, text = self.run_brief([CODE_FILE], "code", approved("code", "security", head=OLD),
                                    carry=([HEAD, OLD], None))
        self.assertIn(f"- code: not needed: approved at {OLD[:12]}", text)
        self.assertEqual(code, 1)

    def test_same_family_approval_stays_needed(self):
        code, text = self.run_brief([CODE_FILE], "code", approved("code", "security", family="claude"),
                                    fams=families(posted=("claude",)))
        self.assertIn("- code: needed: same family as the pull request author", text)
        self.assertEqual(code, 0)

    def test_unknown_independence_stays_needed(self):
        code, text = self.run_brief([CODE_FILE], "code", approved("code", "security"), fams={})
        self.assertIn("- code: needed: independence cannot be established", text)
        self.assertEqual(code, 0)

    def test_budget_follows_the_setting(self):
        for host, modules in (("", 4), ("## Reviews\n- Review test modules: 6\n", 6),
                              ("## Reviews\n- Review test modules: lots\n", 4)):
            with self.subTest(host=host):
                _, text = self.run_brief([CODE_FILE], "code", host=host)
                self.assertIn(f"- At most {modules} test modules, only through heavy_run.py, at most two per command.",
                              text)
                self.assertIn("- Name the modules not run.", text)

    def test_size_and_over_limit_note(self):
        _, text = self.run_brief([CODE_FILE], "code", changes=1500)
        self.assertIn("Size: 1500 changed lines (PR size limit 1500)", text)
        self.assertNotIn("note: over the PR size limit", text)
        _, text = self.run_brief([CODE_FILE], "code", changes=1501)
        self.assertIn("note: over the PR size limit; split by pillar (docs/specs/review-scope.md C1 rule 7)", text)
        _, text = self.run_brief([CODE_FILE], "code", changes=900, host="## Reviews\n- PR size limit: 800\n")
        self.assertIn("Size: 900 changed lines (PR size limit 800)", text)
        self.assertIn("note: over the PR size limit", text)

    def test_security_and_diagram_criteria(self):
        _, text = self.run_brief(["skills/demo/scripts/auth_token.py"], "security")
        self.assertIn("NEEDS-VALIDATION always blocks, in every round.", text)
        self.assertIn("authentication, sessions, tokens or credentials: skills/demo/scripts/auth_token.py", text)
        _, text = self.run_brief(["docs/diagrams/flow.html"], "ui")
        self.assertIn("- ui: needed:", text)
        self.assertIn("  - the dark and light files carry the same content;", text)
        self.assertIn("  - the markup is valid.", text)

    def test_later_round_and_fixed_rules(self):
        rework = [comment(marker("code", "REWORK", OLD) + "\nReviewer: codex model=synthetic\nreport")]
        _, text = self.run_brief([CODE_FILE], "code", rework)
        self.assertIn("Round: 2", text)
        self.assertIn("Scope: whole (review rounds not available)", text)
        self.assertIn("Earlier findings: none recorded", text)
        line = f"<!-- fnl-review kind=code head={HEAD} verdict=APPROVE -->"
        self.assertTrue(mc.comment_marker({"body": line, "includesCreatedEdit": False}))
        self.assertIn(f"`<!-- fnl-review kind=code head={HEAD} verdict=APPROVE|REWORK -->`", text)
        self.assertIn("`<!-- fnl-review-blocking <n> -->`", text)
        self.assertTrue(text.rstrip().endswith("## Coordinator notes\n(what the pull request changes and where to look first)"))

    def test_head_moved_and_unreadable(self):
        code, text = self.run_brief([CODE_FILE], "code", head=OLD)
        self.assertEqual((code, text.strip()), (2, "UNKNOWN head moved"))
        out = io.StringIO()
        with patch.object(mc, "gh", side_effect=mc.Unknown("gh pr failed: HTTP 404")), contextlib.redirect_stdout(out):
            code = rb.main(["7", "--repo", "acme/demo", "--kind", "code", "--head", HEAD])
        self.assertEqual(code, 2)
        self.assertTrue(out.getvalue().startswith("UNKNOWN "))
        self.assertNotIn("##", out.getvalue())

    def test_cli_with_fake_gh(self):
        """The script run as a program, against a fake gh on a synthetic PATH: a moved head is UNKNOWN."""
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "gh"
            fake.write_text(FAKE_GH.replace("#!/usr/bin/env python3", "#!" + sys.executable)
                            .replace("@PR@", json.dumps(json.dumps(pr()))).replace("@CONTENTS@", json.dumps("{}")))
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            env = {"PATH": f"{tmp}{os.pathsep}{os.defpath}", "FAKE_FILES": CODE_FILE, "GIT_CEILING_DIRECTORIES": tmp}
            result = subprocess.run([sys.executable, "-I", str(SCRIPT), "7", "--repo", "acme/demo", "--kind", "code",
                                     "--head", OLD], capture_output=True, text=True, env=env, cwd=tmp)
        self.assertEqual((result.returncode, result.stdout.strip()), (2, "UNKNOWN head moved"))

    def test_usage_errors(self):
        for argv in (["7", "--repo", "acme/demo", "--kind", "lint", "--head", HEAD],
                     ["7", "--repo", "acme/demo", "--kind", "code,code", "--head", HEAD],
                     ["7", "--repo", "acme/demo", "--kind", "code", "--head", "abc"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(rb.main(argv), 2)
            self.assertTrue(out.getvalue().startswith("UNKNOWN "))


if __name__ == "__main__":
    unittest.main()
