"""Tests for owner exceptions in the hosted merge check (docs/specs/hosted-exceptions.md), on synthetic GitHub answers."""

import io
import unittest
from unittest.mock import patch

from tests.merge_check_fixture import HEAD, OLD, comment, github, marker, mc, owner_answer, pr

NAMED = "1001\n"  # the fixture's `owner`
FILE = ".github/merge-check-owner"


def grant(kind="code", head=HEAD, reviewer="claude", who="owner", edited=False):
    return comment(f"<!-- fnl-exception kind={kind} head={head} reviewer={reviewer} -->", who=who, cid=301,
                   edited=edited)


def review(kind="code", second="Reviewer: claude model=synthetic exception=301", who="owner"):
    return comment(marker(kind, "APPROVE") + f"\n{second}\nreport", who=who, cid=1201)


SECURITY = comment(marker("security", "APPROVE") + "\nReviewer: codex model=synthetic\nreport", cid=1202)


class HostedCase(unittest.TestCase):
    def check(self, data, graph, *extra):
        """merge_check.py as the workflow runs it; the workflow's token names no login."""
        out = io.StringIO()
        with patch.object(mc, "gh", github(dict(data, baseRefOid=OLD), graph)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", side_effect=lambda repo, who: who in ("owner", "bot-reviewer")), \
                patch.object(mc, "compare", return_value=([{"filename": "x.py", "status": "modified"}], OLD)), \
                patch.object(mc, "required_kinds", return_value=({"code", "security"}, [])), \
                patch.dict(mc.counted_exceptions.__globals__, {"host_login": self.no_login}), \
                patch("sys.stdout", out):
            code = mc.main(["7", "--repo", "acme/demo", "--ci-context", "merge-check", *extra])
        return code, out.getvalue()

    def no_login(self):
        self.fail("the hosted check read a login")

    def evidence(self, out):
        lines = [line for line in out.splitlines() if line.startswith("exception evidence ")]
        self.assertEqual(len(lines), 1, out)
        return lines[0].removeprefix("exception evidence ")


class HostedExceptionTest(HostedCase):
    def test_an_exception_by_the_named_account_counts(self):
        data = pr(comments=[grant(), review(), SECURITY], merge_state="BLOCKED")
        code, out = self.check(data, owner_answer(data, NAMED))
        self.assertEqual(code, 4, out)
        self.assertIn(f"ok    code review: owner exception 301 at {HEAD[:12]}", out)
        self.assertIn("cannot see the local ledger, so the review's dispatch is unverified", out)
        self.assertTrue(out.rstrip().endswith("MERGE OWNER ONLY: a review counts only as an owner exception; the owner "
                                              "merges by hand"), out)
        self.assertNotIn("MERGE OK", out)
        self.assertRegex(self.evidence(out), r"\A301,1201:[0-9a-f]{64}\Z")

    def test_a_pull_request_without_an_exception_keeps_exit_0_and_reads_no_owner_file(self):
        code, out = self.check(pr(), AssertionError("GraphQL read"))
        self.assertEqual(code, 0, out)
        self.assertNotIn("exception", out)

    def test_every_other_exception_counts_for_nothing_and_says_why(self):
        other = "its author is not the account " + FILE + " names"
        malformed = FILE + " on the default branch does not hold one GitHub user ID"
        cases = [
            ("another writer", [grant(who="bot-reviewer"), review()], {}, other),
            ("edited", [grant(edited=True), review()], {}, "it was edited"),
            ("wrong kind", [grant(kind="security"), review()], {}, "it names kind security"),
            ("wrong head", [grant(head=OLD), review()], {}, f"it names head {OLD[:12]}"),
            ("wrong family", [grant(reviewer="codex"), review()], {}, "it names reviewer codex"),
            ("no such comment", [review()], {}, "the pull request has no such comment"),
            ("missing file", [grant(), review()], {"owner_file": None}, "the default branch has no " + FILE),
            ("another base", [grant(), review()], {"base": "release"}, "the pull request is not into the default branch"),
            ("edited while read", [grant(), review()], {"c301": {"includesCreatedEdit": True}}, "changed while it was read"),
            ("removed while read", [grant(), review()], {"c301": None}, "changed while it was read"),
            ("a bot", [grant(), review()], {"c301": {"author": {"__typename": "Bot", "login": "owner"}}}, other),
        ] + [(f"file {text!r}", [grant(), review()], {"owner_file": text}, malformed) for text in
             ("", "1001", "owner\n", "01001\n", "1001\n1002\n", " 1001\n", "1001\r\n", "-1\n", "0\n", "\u0661\n")]
        for name, comments, answer, reason in cases:
            with self.subTest(name):
                data = pr(comments=[*comments, SECURITY])
                code, out = self.check(data, owner_answer(data, **{"owner_file": NAMED, **answer}))
                self.assertEqual(code, 1, out)
                self.assertIn("BLOCK code review: comment 301 is no owner exception for this kind, head and reviewer: ", out)
                self.assertIn(reason, out)
                self.assertNotIn("exception evidence", out)

    def test_a_failed_read_counts_for_nothing(self):
        data = pr(comments=[grant(), review(), SECURITY])
        errors = owner_answer(data, NAMED) | {"errors": [{"message": "partial"}]}
        for graph in (mc.Unknown("gh api failed: HTTP 502"), {}, {"data": {"repository": None}}, [], errors):
            with self.subTest(graph=graph):
                code, out = self.check(data, graph)
                self.assertEqual(code, 1, out)
                self.assertIn("BLOCK code review: comment 301 is no owner exception", out)

    def test_the_review_itself_must_pass_every_other_check(self):
        for comments in ([grant(), review(who="stranger")], [grant(), review(second="Reviewer: claude exception=301 exception=302")],
                         [grant()]):
            with self.subTest(comments=len(comments)):
                data = pr(comments=[*comments, SECURITY])
                self.assertEqual(self.check(data, owner_answer(data, NAMED))[0], 1)

    def test_a_review_changed_during_the_first_read_is_pending(self):
        data = pr(comments=[grant(), review(), SECURITY])
        for change in (None, {"includesCreatedEdit": True}, {"body": "other"}):
            with self.subTest(change=change):
                code, out = self.check(data, owner_answer(data, NAMED, c1201=change))
                self.assertEqual(code, 3, out)
                self.assertNotIn("exception evidence", out)

    def test_running_checks_still_wait(self):
        data = pr(comments=[grant(), review(), SECURITY], checks=[{"name": "validate", "status": "IN_PROGRESS"}])
        code, out = self.check(data, owner_answer(data, NAMED))
        self.assertEqual(code, 3, out)

    def test_the_owner_file_is_read_from_the_default_branch_only(self):
        # Criterion 3: whatever the pull request (a fork's too) holds, the query names the default branch alone.
        data = dict(pr(comments=[grant(), review(), SECURITY]), isCrossRepository=True)
        seen = []
        answer = github(dict(data, baseRefOid=OLD), owner_answer(data, "1002\n"))
        with patch.dict(globals(), {"github": lambda *_: lambda *args: seen.append(args) or answer(*args)}):
            code, out = self.check(data, None)
        self.assertEqual(code, 1, out)
        queries = [args for args in seen if args[:2] == ("api", "graphql")]
        self.assertEqual(len(queries), 1)
        text = " ".join(queries[0])
        self.assertIn('object(expression: "HEAD:' + FILE + '")', text)
        self.assertNotIn(HEAD, text)
        self.assertFalse([args for args in seen if "merge-check-owner" in " ".join(args) and args not in queries])


class RecheckTest(HostedCase):
    """The read right before a success status: any change, or a read that fails, is pending (exit 3)."""

    def setUp(self):
        self.data = pr(comments=[grant(), review(), SECURITY])
        code, out = self.check(self.data, owner_answer(self.data, NAMED))
        self.assertEqual(code, 4, out)
        self.value = self.evidence(out)

    def recheck(self, graph, value=None):
        return self.check(self.data, graph, "--recheck", value or self.value)[0]

    def test_the_same_answer_passes(self):
        self.assertEqual(self.recheck(owner_answer(self.data, NAMED)), 0)

    def test_an_edited_or_removed_comment_or_another_owner_is_pending(self):
        edited = {"includesCreatedEdit": True, "lastEditedAt": "2026-12-26T01:00:00Z"}
        moved = dict(self.data, headRefOid=OLD)
        for name, graph in {
            "exception edited": owner_answer(self.data, NAMED, c301=edited),
            "exception removed": owner_answer(self.data, NAMED, c301=None),
            "review edited": owner_answer(self.data, NAMED, c1201=edited),
            "review removed": owner_answer(self.data, NAMED, c1201=None),
            "body differs": owner_answer(self.data, NAMED, c1201={"body": "other"}),
            "another owner": owner_answer(self.data, "1002\n"),
            "file removed": owner_answer(self.data),
            "file malformed": owner_answer(self.data, "x"),
            "another base": owner_answer(self.data, NAMED, base="release"),
            "another head": owner_answer(moved, NAMED),
            "closed": owner_answer(dict(self.data, state="CLOSED"), NAMED),
            "failed read": mc.Unknown("gh api failed"),
            "empty answer": {},
        }.items():
            with self.subTest(name):
                self.assertEqual(self.recheck(graph), 3)

    def test_an_unrelated_comment_changes_nothing(self):
        later = dict(self.data, comments=[*self.data["comments"], comment("thanks", who="stranger")])
        self.assertEqual(self.recheck(owner_answer(later, NAMED)), 0)

    def test_malformed_evidence_is_pending(self):
        for value in (self.value + "\n" + self.value, "301", ":" + "0" * 64, "301:" + "0" * 64):
            with self.subTest(value=value):
                self.assertEqual(self.recheck(owner_answer(self.data, NAMED), value), 3)

    def test_it_needs_the_hosted_status(self):
        with patch.object(mc, "gh", side_effect=AssertionError), patch("sys.stdout", io.StringIO()):
            self.assertEqual(mc.main(["7", "--repo", "acme/demo", "--recheck", self.value]), 2)


class UnmarkedCommentTest(unittest.TestCase):
    def test_a_comment_nobody_checked_never_counts(self):
        with patch.dict(mc.counted_exceptions.__globals__, {"host_login": lambda: "owner"}):
            self.assertEqual(mc.counted_exceptions([grant()]), {})
            self.assertEqual(mc.hosted_exceptions([grant()]), {})


if __name__ == "__main__":
    unittest.main()
