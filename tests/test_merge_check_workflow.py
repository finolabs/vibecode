"""The shell steps of the hosted merge check, run with a stand-in `gh` over synthetic pull requests."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/merge-check.yml"
A, B = "a" * 40, "b" * 40
GH = """#!/bin/sh
# gh api [--paginate] <path> --jq <filter>: the filter over a fixture; a status post is recorded
[ "$2" != --paginate ] || shift
case "$2" in
  graphql)
    for last; do :; done
    jq '{data: {repository: {pullRequest: (.[] | select(.number == 1) | {state: (.state | ascii_upcase), baseRefName: .base.ref,
      headRefOid: .head.sha, isDraft: .draft, body, lastEditedAt: .edited, timelineItems: {filteredCount: .moves}})}}}' \
      "$FIXTURES/pulls.json" | jq -r "$last";;
  */statuses/*) printf '%s\\n' "$@" > "$FIXTURES/posted";;
  *'/pulls?state=open&per_page=100') jq -r "$4" "$FIXTURES/pulls.json";;
  */pulls/*) jq --argjson n "${2##*/}" '.[] | select(.number == $n)' "$FIXTURES/pulls.json" | jq -r "$4";;
  *) exit 1;;
esac
"""


def pull(number, sha=A, ref="topic", repo="owner/project", base="main", state="open", body="text", edited=None, moves=0):
    return {"number": number, "state": state, "draft": False, "body": body, "edited": edited, "moves": moves, "base": {"ref": base},
            "head": {"sha": sha, "ref": ref, "repo": repo and {"full_name": repo}}}


@unittest.skipUnless(shutil.which("jq"), "jq is not installed")
class HostedMergeCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.tool("gh", GH)
        self.steps = [textwrap.dedent(part.split("\n\n  check:")[0]) for part in WORKFLOW.read_text().split("run: |\n")[1:]]
        self.assertEqual(len(self.steps), 2)

    def tool(self, name, text):
        (self.base / name).write_text(text)
        (self.base / name).chmod(0o700)

    def run_step(self, index, pulls, **env):
        (self.base / "pulls.json").write_text(json.dumps(pulls))
        (self.base / "output").write_text("")
        return subprocess.run(["bash", "-e", "-c", self.steps[index]], text=True, capture_output=True, cwd=self.base, env={
            "PATH": f"{self.base}:{os.environ['PATH']}", "FIXTURES": str(self.base), "REPO": "owner/project",
            "BASE": "main", "GITHUB_OUTPUT": str(self.base / "output"), "GITHUB_SERVER_URL": "https://example.com",
            "GITHUB_RUN_ID": "1", **env})

    def selected(self, pulls, **env):
        result = self.run_step(0, pulls, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return (self.base / "output").read_text()

    def finished(self, pulls, sha=A, ref="topic", repo="owner/project"):
        return self.selected(pulls, EVENT="workflow_run", NUMBER="", HEAD_REPO=repo, HEAD_BRANCH=ref, HEAD_SHA=sha)

    def test_a_finished_workflow_finds_its_own_pull_request(self):
        own, fork = pull(1), pull(2, repo="someone/project")
        self.assertEqual(self.finished([own, fork]), "numbers=[1]\n")
        self.assertEqual(self.finished([own, fork], repo="someone/project"), "numbers=[2]\n")
        self.assertEqual(self.finished([own, pull(3)]), "numbers=[1,3]\n")

    def test_a_finished_workflow_finds_nothing_else(self):
        for other in (pull(1, sha=B), pull(1, ref="else"), pull(1, repo="someone/project"), pull(1, repo=None),
                      pull(1, base="release")):
            with self.subTest(other=other):
                self.assertEqual(self.finished([other]), "numbers=[]\n")

    def test_a_comment_names_an_open_pull_request_into_the_default_branch(self):
        pulls = [pull(1), pull(2, base="release"), pull(3, state="closed")]
        for number, expected in (("1", "[1]"), ("2", "[]"), ("3", "[]")):
            with self.subTest(number=number):
                self.assertEqual(self.selected(pulls, EVENT="issue_comment", NUMBER=number), f"numbers={expected}\n")
        self.assertEqual(self.run_step(0, pulls, EVENT="issue_comment", NUMBER="1/files").returncode, 1)

    def test_only_the_default_branch_starts_and_supplies_the_check(self):
        # docs/specs/hosted-exceptions.md rules 2 and 8.
        text = WORKFLOW.read_text()
        triggers = text.split("\non:\n")[1].split("\npermissions:")[0]
        self.assertEqual(re.findall(r"^  (\w+):", triggers, re.M), ["issue_comment", "workflow_run"])
        self.assertEqual(re.findall(r"^          ref: (.*)$", text, re.M), ["${{ github.event.repository.default_branch }}"])
        self.assertEqual(text.count("actions/checkout@"), 1)
        self.assertNotIn("git checkout", text)
        self.assertNotIn("inputs", text)
        self.assertEqual(re.findall(r"^ +([a-z-]+): (read|write)$", text, re.M),
                         [("pull-requests", "read"), ("contents", "read"), ("pull-requests", "read"), ("statuses", "write")])

    def posted(self, pulls, code=0, later=None, evidence="", recheck=0):
        """The status posted for pull request 1; `later` is what GitHub holds once the check has read it."""
        (self.base / "posted").unlink(missing_ok=True)
        (self.base / "later.json").write_text(json.dumps(later or pulls))
        self.tool("git", "#!/bin/sh\n")
        real = shutil.which("python3")
        (self.base / "rechecked").unlink(missing_ok=True)
        self.tool("python3", f'#!/bin/sh\ncase "$2" in -c) exec {real} "$@";; esac\n'
                             f'case "$*" in *--recheck*) for last; do :; done; printf %s "$last" > {self.base}/rechecked; '
                             f'[ ! -e {self.base}/posted ] || exit 9; exit {recheck};; esac\n'
                             f"printf '%s' '{evidence}'\n"
                             f"cp {self.base}/later.json {self.base}/pulls.json; printf 'head {A}\\n::error::from a file name\\n'; exit {code}\n")
        result = self.run_step(1, pulls, number="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.output = result.stdout.splitlines()
        return (self.base / "posted").read_text() if (self.base / "posted").exists() else None

    def test_each_result_posts_its_state_on_the_head(self):
        for code, state in ((0, "success"), (1, "failure"), (2, "error"), (3, "pending")):
            with self.subTest(code=code):
                text = self.posted([pull(1), pull(2, sha=B), pull(3, base="release")], code)
                self.assertIn(f"repos/owner/project/statuses/{A}\n", text)
                self.assertIn(f"state={state}\n", text)

    EVIDENCE = "exception evidence 301,1201:" + "c" * 64 + "\n"

    def test_an_owner_exception_is_read_again_before_success(self):
        text = self.posted([pull(1)], 4, evidence=self.EVIDENCE)
        self.assertIn("state=success\n", text)
        self.assertIn("description=Owner exception counted; owner merges by hand\n", text)
        self.assertEqual((self.base / "rechecked").read_text(), "301,1201:" + "c" * 64)

    def test_a_changed_or_unread_exception_is_pending(self):
        for code in (1, 2, 3, 9):
            with self.subTest(recheck=code):
                self.assertIn("state=pending\n", self.posted([pull(1)], 4, evidence=self.EVIDENCE, recheck=code))

    def test_missing_or_repeated_evidence_is_never_a_success(self):
        for evidence in ("", self.EVIDENCE + self.EVIDENCE.replace("301", "302")):
            with self.subTest(evidence=evidence):
                self.assertIn("state=pending\n", self.posted([pull(1)], 4, evidence=evidence))

    def test_an_exception_never_turns_another_state_into_success(self):
        self.assertIn("state=error\n", self.posted([pull(1), pull(2)], 4, evidence=self.EVIDENCE))
        self.assertIn("state=pending\n", self.posted([pull(1)], 4, later=[pull(1, body="new")], evidence=self.EVIDENCE))
        self.assertIn("state=success\n", self.posted([pull(1)], 0))
        self.assertFalse((self.base / "rechecked").exists())

    def test_a_head_shared_by_two_pull_requests_is_never_a_success(self):
        self.assertIn("state=error\n", self.posted([pull(1), pull(2, repo="someone/project")]))

    def test_a_pull_request_that_changed_during_its_check_is_never_a_success(self):
        # The last two were undone before the second read.
        for later in (pull(1, body="other text"), pull(1, sha=B), pull(1, edited="2026-12-04T01:00:00Z"), pull(1, moves=2)):
            with self.subTest(later=later):
                self.assertIn("state=pending\n", self.posted([pull(1)], later=[later]))
        for later in (pull(1, base="release"), pull(1, state="closed")):
            with self.subTest(later=later):
                self.assertIsNone(self.posted([pull(1)], later=[later]))

    def test_the_output_cannot_act_as_a_workflow_command(self):
        self.posted([pull(1)])
        self.assertRegex(self.output[0], r"\A::stop-commands::[0-9a-f]{32}\Z")
        mark = self.output[0].split("::")[2]
        self.assertLess(self.output.index("::error::from a file name"), self.output.index(f"::{mark}::"))


if __name__ == "__main__":
    unittest.main()
