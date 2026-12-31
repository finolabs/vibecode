"""Tests for skills/review-gate/scripts/merge_check.py: --auto-merge."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.merge_check_fixture import HEAD, OLD, comment, fam, github, marker, mc, owner_answer, pr, reviewed


class AutoMergeFlagTest(unittest.TestCase):
    """--auto-merge: AUTO-MERGE OK only on MERGE OK with the setting on; blocked keeps its own answer."""

    def main(self, data, *extra, setting=("on", "project"), receipt=None,
             families=fam("claude", posted={"codex"}), graph=None, away=False,
             compare=lambda repo, base, head, number: ([{"filename": "x.py", "status": "modified"}], OLD)):
        data = dict(data, baseRefOid=OLD)
        out = __import__("io").StringIO()
        with patch.object(mc, "gh", github(data, graph)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", return_value=True), \
                patch.object(mc, "local_receipt", lambda head, repo, *, base: receipt), \
                patch.object(mc, "auto_merge_setting", return_value=setting) as effective, \
                patch.object(mc, "compare", side_effect=compare), \
                patch.object(mc, "required_kinds", return_value=({"code", "security"}, [])), \
                patch.object(mc, "independent_families", return_value=families), \
                patch.object(mc, "away_receipt", return_value=False) as receipts, \
                patch.object(mc, "away_covered", return_value=away), \
                patch("sys.stdout", out):
            code = mc.main(["7", "--repo", "acme/demo", *extra])
        self.away = receipts
        return code, out.getvalue(), effective

    def test_on_prints_auto_merge_ok_and_off_asks_the_owner(self):
        code, out, effective = self.main(pr(), "--auto-merge")
        self.assertEqual(code, 0, out)
        self.assertIn("MERGE OK", out)
        self.assertIn("auto-merge: on (project)", out)
        self.assertTrue(out.rstrip().endswith("AUTO-MERGE OK: merge pinned to the head above without asking"), out)
        effective.assert_called_once_with("acme/demo")
        code, out, _ = self.main(pr(), "--auto-merge", setting=("off", "user"))
        self.assertEqual(code, 1, out)
        self.assertIn("auto-merge: off (user)", out)
        self.assertTrue(out.rstrip().endswith("AUTO-MERGE NO: ask the owner"), out)

    def test_blocked_check_keeps_its_answer_and_never_reads_the_setting(self):
        code, out, effective = self.main(pr(comments=[]), "--auto-merge")
        self.assertEqual(code, 1, out)
        self.assertIn("MERGE BLOCKED", out)
        self.assertNotIn("AUTO-MERGE", out)
        effective.assert_not_called()

    def test_plain_and_independent_note_only_when_on(self):
        note = "note  auto-merge: on (project); before asking the owner, run this check again with --auto-merge"
        for flags in ((), ("--independent",)):
            for setting in (("on", "project"), ("off", "user")):
                with self.subTest(flags=flags, setting=setting):
                    code, out, effective = self.main(pr(), *flags, setting=setting)
                    self.assertEqual(code, 0, out)
                    self.assertIn("MERGE OK", out)
                    self.assertEqual(note in out, setting[0] == "on")
                    effective.assert_called_once_with("acme/demo")

    def test_note_is_absent_under_a_live_away_lease_that_covers_the_repository(self):
        for flags in ((), ("--independent",)):
            with self.subTest(flags=flags):
                code, out, _ = self.main(pr(), *flags, away=True)
                self.assertEqual(code, 0, out)
                self.assertNotIn("note  auto-merge:", out)

    def test_away_covered_asks_for_this_repository_and_reads_an_error_as_no_lease(self):
        away_lease = __import__("away_lease")
        with patch.object(away_lease, "covered_lease", side_effect=[{"id": "x"}, None, ValueError("unsafe")]) as lease:
            self.assertEqual([mc.away_covered("Acme/Demo.git") for _ in range(3)], [True, False, False])
        self.assertEqual(lease.call_args[0][2], "github.com/acme/demo")

    def test_plain_note_is_absent_for_blocked_and_other_modes(self):
        for data, flags, expected in ((pr(comments=[]), (), 1),
                                      (pr(), ("--preflight",), 0),
                                      (pr(), ("--ci-context", "merge-check"), 0)):
            with self.subTest(flags=flags, expected=expected):
                code, out, effective = self.main(data, *flags)
                self.assertEqual(code, expected, out)
                self.assertNotIn("note  auto-merge:", out)
                effective.assert_not_called()

    def test_a_local_receipt_stands_in_for_absent_hosted_checks_only(self):
        red = pr(checks=[{"name": "validate", "conclusion": "FAILURE"}])
        with patch.object(mc, "hosted_expected", return_value=None):
            self.assertEqual(self.main(red, receipt=(True, "matches"))[0], 0)  # the ordinary check takes the receipt
            code, out, effective = self.main(red, "--auto-merge", receipt=(True, "matches"))
            self.assertEqual(code, 1, out)
            self.assertIn("MERGE BLOCKED", out)
            effective.assert_not_called()
            code, out, _ = self.main(pr(checks=[]), "--auto-merge", receipt=(True, "matches"))
        self.assertEqual(code, 0, out)
        self.assertIn(f"ok    checks: local receipt ({HEAD[:12]}) of the approved check list", out)
        self.assertIn("AUTO-MERGE OK", out)

    def test_an_incomplete_file_list_is_unknown(self):
        def fails(repo, base, head, number):
            raise mc.Unknown("the compare API did not list every changed file")
        code, out, effective = self.main(pr(), "--auto-merge", compare=fails)
        self.assertEqual(code, 2, out)
        self.assertIn("UNKNOWN auto-merge needs every changed file listed", out)
        self.assertNotIn("MERGE OK", out)
        effective.assert_not_called()
        self.assertEqual(self.main(pr(), compare=fails)[0], 0)  # the ordinary check keeps code + security

    def test_the_checked_head_is_the_one_the_merge_pins_and_a_moved_head_blocks(self):
        code, out, _ = self.main(pr(), "--auto-merge")
        self.assertEqual(code, 0, out)
        printed = [line.split()[1] for line in out.splitlines() if line.startswith("head ")]
        self.assertEqual(printed, [HEAD])  # the full SHA step 2 passes to --match-head-commit
        procedure = (Path(__file__).resolve().parents[1] / "skills/review-gate/references/merge-check.md").read_text()
        self.assertIn("gh pr merge <number> --merge --match-head-commit <the head it printed>", procedure)
        moved = dict(pr(), headRefOid="c" * 40)  # a push after the reviews: their markers name the old head
        code, out, effective = self.main(moved, "--auto-merge")
        self.assertEqual(code, 1, out)
        self.assertIn("MERGE BLOCKED", out)
        self.assertNotIn("AUTO-MERGE", out)
        effective.assert_not_called()

    def test_the_chat_notice_repeats_every_stop_due_line(self):
        procedure = (Path(__file__).resolve().parents[1] / "skills/review-gate/references/merge-check.md").read_text()
        step = next(line for line in procedure.splitlines() if line.startswith("3. Run ") and "auto_merge.py record" in line)
        self.assertIn("prints the one line to post in chat. Post it as one line that also repeats the text of every "
                      "`stop due` line the check printed, one per stopped kind.", step)

    def test_skipped_or_neutral_checks_alone_never_auto_merge(self):
        for checks in ([{"name": "validate", "conclusion": "SKIPPED"}],
                       [{"name": "validate", "conclusion": "SKIPPED"}, {"name": "lint", "conclusion": "NEUTRAL"}]):
            with self.subTest(checks=checks):
                self.assertEqual(self.main(pr(checks=checks))[0], 0)  # the ordinary check keeps accepting them
                code, out, effective = self.main(pr(checks=checks), "--auto-merge")
                self.assertEqual(code, 1, out)
                self.assertIn("no check succeeded", out)
                effective.assert_not_called()
        mixed = [{"name": "validate", "conclusion": "SUCCESS"}, {"name": "docs", "conclusion": "SKIPPED"}]
        self.assertEqual(self.main(pr(checks=mixed), "--auto-merge")[0], 0)

    def test_auto_merge_checks_independence_without_the_flag(self):
        same = fam("claude", posted={"codex", "claude"})
        code, out, effective = self.main(pr(comments=reviewed("codex", "claude")), "--auto-merge", families=same)
        self.assertEqual(code, 1, out)
        self.assertIn("BLOCK independent security review: same family", out)
        effective.assert_not_called()
        self.assertEqual(self.main(pr(comments=reviewed("codex", "claude")), families=same)[0], 0)  # not asked
        code, out, effective = self.main(pr(), "--auto-merge", families=None)
        self.assertNotEqual(code, 0, out)  # unknown families never pass
        effective.assert_not_called()

    def test_refuses_with_kinds_lane_and_ci_context(self):
        for extra in (["--kinds"], ["--lane"], ["--ci-context", "merge-check"]):
            self.assertEqual(self.main(pr(), "--auto-merge", *extra)[0], 2, extra)


def exception_note(cid, head=HEAD, kind="code", reviewer="claude", who="owner"):
    """An owner exception comment (docs/specs/review-scope.md D1 rule 2)."""
    return comment(f"<!-- fnl-exception kind={kind} head={head} reviewer={reviewer} -->", who=who, cid=cid)


def excepted(cid, kind="code", head=HEAD, reviewer="claude"):
    """An APPROVE marker made under owner exception `cid`."""
    return comment(marker(kind, "APPROVE", head) + f"\nReviewer: {reviewer} model=synthetic exception={cid}\nreport",
                   cid=900 + cid)


def exception_families(recorded=301, authors=("codex",)):
    data = fam(*authors, posted={"claude", "antigravity"})
    # Only the dispatches of the markers made under an exception (`excepted`: comment 900 + the exception's id)
    # recorded one; every other dispatch recorded none (security B1 of PR 526 reads both).
    marked = {f"d-{family}-{900 + cid}" for family in ("claude", "antigravity") for cid in (301, 302)}
    return {**data, "reviews_at": lambda head: data["reviews"],
            "exception_of": lambda dispatch: recorded if dispatch in marked else None}


class OwnerExceptionMergeTest(unittest.TestCase):
    """docs/specs/review-scope.md D3 for `merge_check.py`."""

    main = AutoMergeFlagTest.main

    def login(self, name="owner"):
        return patch.dict(mc.counted_exceptions.__globals__, {"host_login": lambda: name})

    def security(self):
        return comment(marker("security", "APPROVE") + "\nReviewer: antigravity model=synthetic\nreport")

    OWNER_ONLY = "MERGE OWNER ONLY: a review counts only as an owner exception; the owner merges by hand"

    def test_an_exception_at_the_head_counts_only_as_an_owner_exception(self):
        comments = [exception_note(301), excepted(301), self.security()]
        with self.login():
            code, out, effective = self.main(pr(comments=comments), "--independent",
                                             families=exception_families())
            # Manual-only evidence is never MERGE OK and records no away receipt (security B2 of PR 526).
            self.assertEqual(code, 1, out)
            self.assertIn(f"ok    code review: owner exception 301 at {HEAD[:12]}", out)
            self.assertIn("ok    code reviewer: claude under owner exception 301, not independent", out)
            self.assertNotIn("independent code review: different family", out)
            self.assertNotIn("MERGE OK", out)
            self.assertTrue(out.rstrip().endswith(self.OWNER_ONLY), out)
            self.away.assert_not_called()
            code, out, effective = self.main(pr(comments=comments), "--auto-merge", families=exception_families())
        self.assertEqual(code, 1, out)
        self.assertNotIn("MERGE OK", out)
        self.assertIn(self.OWNER_ONLY, out)
        self.assertTrue(out.rstrip().endswith("AUTO-MERGE NO: a review counts only as an owner exception; the owner "
                                              "merges by hand"), out)
        effective.assert_not_called()
        self.away.assert_not_called()

    def test_a_valid_exception_under_a_live_lease_records_no_away_receipt(self):
        # Security B2 of PR 526: the afk merge gate runs --independent; a live lease would take MERGE OK as its go.
        comments = [exception_note(301, reviewer="antigravity"), excepted(301, reviewer="antigravity"),
                    comment(marker("security", "APPROVE") + "\nReviewer: antigravity model=synthetic\nreport")]
        with self.login(), patch.object(mc, "away_receipt", return_value=True) as away:
            out = __import__("io").StringIO()
            with patch.object(mc, "gh", github(dict(pr(comments=comments), baseRefOid=OLD))), \
                    patch.object(mc, "adoption_at", return_value=(False, False)), \
                    patch.object(mc, "permission", return_value=True), \
                    patch.object(mc, "compare", return_value=([{"filename": "x.py", "status": "modified"}], OLD)), \
                    patch.object(mc, "required_kinds", return_value=({"code", "security"}, [])), \
                    patch.object(mc, "independent_families", return_value=exception_families()), \
                    patch("sys.stdout", out):
                code = mc.main(["7", "--repo", "acme/demo", "--independent"])
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn("ok    code reviewer: antigravity under owner exception 301, not independent", out.getvalue())
        self.assertTrue(out.getvalue().rstrip().endswith(self.OWNER_ONLY), out.getvalue())
        self.assertNotIn("receipt:", out.getvalue())
        away.assert_not_called()

    def test_an_exception_by_another_account_or_without_a_login_never_counts(self):
        comments = [exception_note(301, who="org-admin"), excepted(301), self.security()]
        for login, data in (("owner", comments), (None, [exception_note(301), *comments[1:]]),
                            ("owner", [exception_note(301, head=OLD), *comments[1:]])):
            with self.subTest(login=login), self.login(login):
                code, out, _ = self.main(pr(comments=data), "--independent", families=exception_families())
                self.assertEqual(code, 1, out)
                self.assertIn("BLOCK code review: comment 301 is no owner exception", out)

    def test_the_dispatch_must_record_the_exception_and_may_name_an_author_family(self):
        comments = [exception_note(301), excepted(301), self.security()]
        with self.login():
            code, out, _ = self.main(pr(comments=comments), "--independent", families=exception_families(recorded=None))
            self.assertIn("BLOCK independent code review: its review dispatch recorded no owner exception 301", out)
            self.assertEqual(code, 1)
            # Q7, owner decision 10/12/2026: an exception naming an author family counts, as an owner exception only.
            code, out, _ = self.main(pr(comments=comments), "--independent",
                                     families=exception_families(authors=("claude",)))
            self.assertIn("ok    code reviewer: claude under owner exception 301, not independent", out)
            self.assertNotIn("names an author family", out)
            self.assertNotIn("MERGE OK", out)
            self.assertTrue(out.rstrip().endswith(self.OWNER_ONLY), out)
            self.assertEqual(code, 1)

    def test_a_dispatch_that_recorded_an_exception_never_counts_as_an_ordinary_approval(self):
        # Security B1 of PR 526: the marker omits `exception=`, but its dispatch recorded exception 301.
        plain = comment(marker("code", "APPROVE") + "\nReviewer: claude model=synthetic\nreport", cid=1201)
        data = fam("codex", posted={"claude", "antigravity"})
        families = {**data, "reviews_at": lambda head: data["reviews"],
                    "exception_of": lambda dispatch: 301 if dispatch == "d-claude-1201" else None}
        with self.login():
            for extra in (("--independent",), ("--auto-merge",)):
                with self.subTest(extra=extra):
                    code, out, effective = self.main(pr(comments=[exception_note(301), plain, self.security()]),
                                                     *extra, families=families)
                    self.assertEqual(code, 1, out)
                    self.assertIn("BLOCK independent code review: its review dispatch recorded owner exception 301, "
                                  "which the marker does not name", out)
                    self.assertNotIn("independent code review: different family", out)
                    self.assertIn("MERGE BLOCKED", out)
                    self.away.assert_not_called()
                    effective.assert_not_called()

    def test_the_hosted_status_says_it_counts_no_owner_exception(self):
        # Code B6 of PR 526: the workflow token names no owner, so no exception counts there; a note says so.
        comments = [exception_note(301), excepted(301), self.security()]
        with self.login(None):
            code, out, _ = self.main(pr(comments=comments), "--ci-context", "merge-check")
        self.assertEqual(code, 1, out)
        self.assertIn("BLOCK code review: comment 301 is no owner exception", out)
        self.assertIn("note  the hosted status cannot read the owner's login, so it counts no owner exception; the "
                      "owner merges by hand after the local merge check", out)

    def test_a_default_branch_with_the_owner_file_needs_the_login_and_the_id(self):
        # docs/specs/hosted-exceptions.md rule 6.
        data = pr(comments=[exception_note(301), excepted(301), self.security()])
        refused = "BLOCK code review: comment 301 is no owner exception for this kind, head and reviewer by the host CLI's login"
        named = "its author is not the account .github/merge-check-owner names"
        for login, graph, reason in (
                ("owner", owner_answer(data, "1001\n"), None),
                ("owner", owner_answer(data, "1002\n"), named),
                ("bot-reviewer", owner_answer(data, "1001\n"), "its author is not that login"),
                (None, owner_answer(data, "1001\n"), "the login could not be read"),
                ("owner", owner_answer(data, "owner\n"), "does not hold one GitHub user ID"),
                ("owner", mc.Unknown("gh api failed: HTTP 502"), "gh api failed"),
                ("owner", owner_answer(data, "1002\n", base="release"), None),  # another base: nothing changes
                ("owner", owner_answer(data), None)):  # no file: nothing changes
            with self.subTest(login=login, reason=reason), self.login(login):
                code, out, _ = self.main(data, "--independent", families=exception_families(), graph=graph)
                self.assertEqual(code, 1, out)
                if reason:
                    self.assertIn(refused, out)
                    self.assertIn(reason, out)
                else:
                    self.assertTrue(out.rstrip().endswith(self.OWNER_ONLY), out)

    def test_auto_merge_and_the_away_gate_refuse_where_the_hosted_check_counts_the_exception(self):
        # docs/specs/hosted-exceptions.md rule 7; the local check still needs the dispatch that recorded it.
        data = pr(comments=[exception_note(301), excepted(301), self.security()])
        graph = owner_answer(data, "1001\n")
        self.assertEqual(self.main(data, "--ci-context", "merge-check", graph=graph)[0], 4)
        with self.login():
            for flag in ("--independent", "--auto-merge"):
                with self.subTest(flag=flag):
                    code, out, effective = self.main(data, flag, families=exception_families(), graph=graph)
                    self.assertEqual(code, 1, out)
                    self.assertIn(self.OWNER_ONLY, out)
                    self.assertNotIn("MERGE OK", out)
                    self.away.assert_not_called()
                    effective.assert_not_called()
                    code, out, _ = self.main(data, flag, families=exception_families(recorded=None), graph=graph)
                    self.assertIn("its review dispatch recorded no owner exception 301", out)
            with patch.object(mc, "ledger_walk", return_value=lambda *_: False):  # the plain check: no such dispatch
                code, out, _ = self.main(data, graph=graph)
        self.assertEqual(code, 1, out)
        self.assertIn("is not recorded by a review dispatch in the local ledger", out)

    def test_a_clean_base_merge_never_carries_an_exception_review(self):
        # The approval under exception 301 named OLD; a base merge review carry accepts made HEAD.
        older = [exception_note(301, head=OLD), excepted(301, head=OLD), self.security()]
        carry = patch.object(mc, "carry_heads", return_value=([HEAD, OLD], None))
        with self.login(), carry:
            for comments in (older, [*older, exception_note(302)]):  # the merge alone, then a new exception alone
                with self.subTest(count=len(comments)):
                    code, out, _ = self.main(pr(comments=comments), "--independent", families=exception_families())
                    self.assertEqual(code, 1, out)
                    self.assertIn(f"BLOCK code review: a review under owner exception 301 at {OLD[:12]} does not carry "
                                  "to this head", out)
            fresh = [*older, exception_note(302), excepted(302)]
            code, out, _ = self.main(pr(comments=fresh), "--auto-merge", families=exception_families(recorded=302))
        self.assertEqual(code, 1, out)
        self.assertIn(f"ok    code review: owner exception 302 at {HEAD[:12]}", out)
        self.assertIn("AUTO-MERGE NO: a review counts only as an owner exception", out)


class MergeOrderNoteTest(unittest.TestCase):
    """docs/specs/review-scope.md Q4: notes before AUTO-MERGE OK, never a gate."""

    MINE = [{"filename": "skills/demo/scripts/tool.py", "status": "modified"},
            {"filename": "CHANGELOG.md", "status": "modified"}]

    def notes(self, others, views, base="main"):
        def fake(*args):
            if args[:2] == ("pr", "list"):
                self.assertEqual(args[args.index("--base") + 1], base)
                return json.dumps(others)
            if args[:2] == ("pr", "view"):
                answer = views[int(args[2])]
                if isinstance(answer, Exception):
                    raise answer
                return json.dumps(answer)
            raise AssertionError(args)
        with patch.object(mc, "gh", side_effect=fake):
            return mc.merge_order_notes("acme/demo", "7", self.MINE, lambda who: who == "owner", base)

    def other(self, *paths, approved=True, head="e" * 40, base="main", second="Reviewer: codex model=synthetic"):
        verdict = "APPROVE" if approved else "REWORK"
        body = marker("code", verdict, head) + f"\n{second}\n" + (
            "" if approved else "<!-- fnl-review-blocking 1 -->\n### Blocking findings\n- B1: x\n")
        return {"headRefOid": head, "baseRefName": base, "comments": [comment(body)],
                "files": [{"path": path} for path in paths]}

    NOTE8 = ("note  merge order: merging this first may cost #8 the carry of its approval (advisory: its carry evidence "
             "is not read); both change ")

    def test_an_approved_pull_request_sharing_a_code_file_gets_a_note(self):
        notes = self.notes([{"number": 7}, {"number": 8}, {"number": 9}, {"number": 10}],
                           {8: self.other("skills/demo/scripts/tool.py", "x.py"), 9: self.other("CHANGELOG.md"),
                            10: self.other("skills/demo/scripts/tool.py", approved=False)})
        self.assertEqual(notes, [self.NOTE8 + "skills/demo/scripts/tool.py"])

    def test_another_base_or_an_approval_under_an_owner_exception_gets_no_note(self):
        # Code B7 of PR 526: only pull requests into the same base, and only an approval that may carry.
        shared = "skills/demo/scripts/tool.py"
        notes = self.notes([{"number": 8}, {"number": 9}],
                           {8: self.other(shared, base="release/0.3"),
                            9: self.other(shared, second="Reviewer: codex model=synthetic exception=301")})
        self.assertEqual(notes, [])
        failed = ["note  merge order: the other open pull requests could not be read; the merge-order check did not run"]
        self.assertEqual(mc.merge_order_notes("acme/demo", "7", self.MINE, lambda who: True, None), failed)

    def test_an_unreadable_list_prints_one_note_and_the_read_is_capped(self):
        failed = ["note  merge order: the other open pull requests could not be read; the merge-order check did not run"]
        self.assertEqual(self.notes({"number": 8}, {}), failed)
        self.assertEqual(self.notes([{"number": 8}], {8: mc.Unknown("gh pr failed")}), failed)
        many = [{"number": n} for n in range(8, 30)]
        notes = self.notes(many, {n: self.other("docs/a.md") for n in range(8, 30)})
        self.assertEqual(notes, ["note  merge order: read only 20 of the other open pull requests"])

    def test_notes_never_change_the_verdict_or_the_exit_status(self):
        def fake(*args):
            if args[:2] == ("pr", "list"):
                return json.dumps([{"number": 8}])
            if args[:2] == ("pr", "view") and args[2] == "8":
                return json.dumps(self.other("x.py"))
            return json.dumps(dict(pr(), baseRefOid=OLD, baseRefName="main"))
        out = __import__("io").StringIO()
        with patch.object(mc, "gh", side_effect=fake), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", return_value=True), \
                patch.object(mc, "auto_merge_setting", return_value=("on", "project")), \
                patch.object(mc, "compare", return_value=([{"filename": "x.py", "status": "modified"}], OLD)), \
                patch.object(mc, "required_kinds", return_value=({"code", "security"}, [])), \
                patch.object(mc, "independent_families", return_value=fam("claude", posted={"codex"})), \
                patch.object(mc, "away_receipt", return_value=False), patch("sys.stdout", out):
            code = mc.main(["7", "--repo", "acme/demo", "--auto-merge"])
        lines = out.getvalue().splitlines()
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(lines[-2:], [MergeOrderNoteTest.NOTE8 + "x.py",
                                      "AUTO-MERGE OK: merge pinned to the head above without asking"])


if __name__ == "__main__":
    unittest.main()
