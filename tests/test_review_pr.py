"""Tests for the review-round readers in scripts/review_pr.py (docs/specs/review-rounds.md 4.3, 5.3, 6.1)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import review_pr as rp

HEAD, OLD, NEW = "a" * 40, "b" * 40, "c" * 40
WRITERS = {"owner", "bot-reviewer"}


def can_write(who):
    return who in WRITERS


can_write.owner = lambda who: who == "owner"  # the admin role; "bot-reviewer" only writes


def marker(kind, verdict, head=HEAD):
    return f"<!-- fnl-review kind={kind} head={head} verdict={verdict} -->"


def ruling(cid, k=1, verdict="fixed", severity="High", disposition="blocking", evidence="checked at the head"):
    return f"- {cid}#B{k}: {verdict}; {severity}; {disposition}; {evidence}"


def report(kind, verdict, head=HEAD, blockers=1, rulings=(), count=None):
    lines = [marker(kind, verdict, head), "Reviewer: codex model=synthetic"]
    if verdict == "REWORK":
        lines.append(f"<!-- fnl-review-blocking {blockers if count is None else count} -->")
    if rulings:
        lines += ["", "### Earlier findings", *rulings]
    if verdict == "REWORK":
        lines += ["", "### Blocking findings", *(f"- B{k}: finding {k}" for k in range(1, blockers + 1))]
    return "\n".join(lines + ["", "### Deferrable", "- B9 is not an id outside the blocking section"])


class History:
    """Comments in posting order, each a minute after the last, with ids from 101."""

    def __init__(self):
        self.comments = []

    def add(self, body, who="owner", edited=False, at=None):
        cid = 101 + len(self.comments)
        self.comments.append({"author": {"login": who}, "body": body, "includesCreatedEdit": edited,
                              "createdAt": at or f"2026-12-01T01:{len(self.comments):02d}:00Z",
                              "url": f"https://github.com/acme/demo/pull/7#issuecomment-{cid}"})
        return cid


class StructureTest(unittest.TestCase):
    def test_only_approve_is_dropped_for_a_malformed_part(self):
        h = History()
        h.add(report("security", "APPROVE"))
        blocked = h.add(report("security", "REWORK").replace("model=synthetic", "part=2/1"))
        h.add(report("security", "APPROVE").replace("model=synthetic", "part=0/2"))
        reports = rp.reports(h.comments, can_write, "security")
        self.assertEqual([item["verdict"] for item in reports], ["APPROVE", "REWORK"])
        self.assertEqual(rp.decide(h.comments, can_write, "security", [HEAD])["cid"], blocked)

    def test_the_marker_first_line_is_unchanged(self):
        body = report("code", "REWORK", blockers=2)
        self.assertTrue(rp.MARKER.fullmatch(body.split("\n", 1)[0]))
        self.assertTrue(rp.comment_marker({"body": body, "includesCreatedEdit": False}))

    def test_valid_counts(self):
        self.assertEqual(rp.blocking_count("REWORK", report("code", "REWORK", blockers=3)), 3)
        self.assertEqual(rp.blocking_count("APPROVE", report("code", "APPROVE")), 0)
        self.assertIsNone(rp.structure_problem("REWORK", report("code", "REWORK", blockers=12)))

    def test_invalid_count_and_id_grammar(self):
        good = report("code", "REWORK", blockers=2)
        for body in (
            marker("code", "REWORK") + "\nReviewer: codex\n### Blocking findings\n- B1: x",  # no count line
            good.replace("fnl-review-blocking 2", "fnl-review-blocking 02"),
            good.replace("fnl-review-blocking 2", "fnl-review-blocking 0"),
            good.replace("fnl-review-blocking 2", "fnl-review-blocking 100"),
            good.replace("fnl-review-blocking 2", "fnl-review-blocking 3"),  # count and ids disagree
            good.replace("- B2:", "- B1:"),  # duplicate
            good.replace("- B2:", "- B3:"),  # gap
            good.replace("- B2:", "- B02:"),  # leading zero
            good.replace("- B2:", "- B2 "),  # no colon
            good.replace("Reviewer: codex model=synthetic\n", "Reviewer: codex model=synthetic\n\n"),  # not line 3
            good.replace("### Blocking findings", "### Findings"),
        ):
            with self.subTest(body=body[-120:]):
                self.assertIsNone(rp.blocking_count("REWORK", body))
                self.assertIn("REWORK needs", rp.structure_problem("REWORK", body))
        for body in (report("code", "APPROVE") + "\n<!-- fnl-review-blocking 1 -->",
                     report("code", "APPROVE") + "\n### Blocking findings\n- B1: x"):
            with self.subTest(body=body[-60:]):
                self.assertIn("APPROVE carries no", rp.structure_problem("APPROVE", body))

    def test_nested_items_are_not_ids(self):
        body = report("code", "REWORK", blockers=1) + "\n  - B7: nested detail of B1"
        body = body.replace("- B1: finding 1", "- B1: finding 1\n  - B7: nested detail")
        self.assertEqual(rp.blocking_count("REWORK", body), 1)
        self.assertEqual(rp.blocking_count("REWORK", body.replace("\n", "\r\n")), 1)

    def test_every_blocking_entry_is_a_numbered_nonempty_finding(self):
        # Security review B3 of PR 530: an unnumbered or empty entry under the heading makes the ids unreadable, so a
        # REWORK's count is unknown and an APPROVE with any entry there is refused.
        good = report("code", "REWORK", blockers=1)
        for extra in ("- Bug note", "* B2: starred", "1. numbered", "+ plus", "- B2:", "- B2: ", "-"):
            with self.subTest(extra=extra):
                body = good.replace("- B1: finding 1", "- B1: finding 1\n" + extra)
                self.assertIsNone(rp.blocking_count("REWORK", body))
                approve = report("code", "APPROVE") + "\n### Blocking findings\n" + extra
                self.assertIn("APPROVE carries no", rp.structure_problem("APPROVE", approve))
        self.assertIsNone(rp.blocking_count("REWORK", good.replace("- B1: finding 1", "- B1:")))
        self.assertIn("APPROVE carries no",
                      rp.structure_problem("APPROVE", report("code", "APPROVE") + "\n### Blocking findings\n- None."))
        self.assertIsNone(rp.structure_problem("APPROVE", report("code", "APPROVE") + "\n### Blocking findings\nNone."))


class RulingTest(unittest.TestCase):
    def setUp(self):
        self.h = History()
        self.first = self.h.add(report("code", "REWORK", OLD, blockers=2))

    def problem(self, body):
        return rp.report_problem(body, self.h.comments, can_write)

    def test_exact_set_is_accepted(self):
        self.assertIsNone(self.problem(report("code", "APPROVE", rulings=[
            ruling(self.first, 1), ruling(self.first, 2, "not fixed", "Medium", "deferrable")])))

    def test_wrong_sets_are_refused(self):
        a, b = ruling(self.first, 1), ruling(self.first, 2)
        for rulings in ([a], [a, b, ruling(self.first, 3)], [a, a, b], [a, ruling(self.first + 50, 2)], [],
                        [a, ruling(self.first, 2, "maybe")], [a, ruling(self.first, 2, severity="high")],
                        [a, ruling(self.first, 2, disposition="later")], [a, ruling(self.first, 2, evidence="")],
                        [a, ruling(self.first, 2, "does not hold")]):
            with self.subTest(rulings=rulings):
                self.assertIsNotNone(self.problem(report("code", "APPROVE", rulings=rulings)))

    def test_a_malformed_ruling_names_its_id_and_fields_and_never_its_text(self):
        a, b = ruling(self.first, 1), f"{self.first}#B2"
        for line, named in (
                (ruling(self.first, 2, "zq"), f"{b} (wrong status)"),
                (ruling(self.first, 2, severity="zq"), f"{b} (wrong severity)"),
                (ruling(self.first, 2, disposition="zq"), f"{b} (wrong disposition)"),
                (ruling(self.first, 2, evidence=""), f"{b} (wrong evidence)"),
                (ruling(self.first, 2, "zq", "zq", "zq"), f"{b} (wrong status, severity, disposition)"),
                (f"- {b}: fixed; High; blocking", f"{b} (wrong evidence)"),
                (f"- {b}: fixed;High; blocking; zq", f"{b} (wrong severity)"),
                (f"- {b} fixed; High; blocking; zq", f"{b} (wrong id)"),
                ("- zq: fixed; High; blocking; zq", f"line 2 (wrong id); missing: {b}"),
                (f"- {self.first}#B02: fixed; High; blocking; zq", f"line 2 (wrong id); missing: {b}"),
                (a, f"{self.first}#B1 repeated; missing: {b}")):
            with self.subTest(line=line):
                problem = self.problem(report("code", "APPROVE", rulings=[a, line]))
                self.assertEqual(problem, "an item under `### Earlier findings` is malformed or repeated: " + named)
                self.assertNotIn("zq", problem)

    def test_does_not_hold_only_on_a_same_head_retry(self):
        h = History()
        cid = h.add(report("code", "REWORK", HEAD))
        body = report("code", "APPROVE", rulings=[ruling(cid, 1, "does not hold")])
        self.assertIsNone(rp.report_problem(body, h.comments, can_write))

    def test_an_omitted_source_report_is_refused(self):
        second = self.h.add(report("code", "REWORK", NEW, blockers=1))  # rules nothing: retires nothing
        only_new = report("code", "APPROVE", rulings=[ruling(second, 1)])
        self.assertIn("not exactly", self.problem(only_new))
        every = report("code", "APPROVE", rulings=[ruling(self.first, 1), ruling(self.first, 2), ruling(second, 1)])
        self.assertIsNone(self.problem(every))

    def test_a_matching_rework_retires_earlier_ids(self):
        second = self.h.add(report("code", "REWORK", NEW, rulings=[ruling(self.first, 1), ruling(self.first, 2)]))
        self.assertIsNone(self.problem(report("code", "APPROVE", rulings=[ruling(second, 1)])))
        self.assertIsNotNone(self.problem(report("code", "APPROVE", rulings=[ruling(second, 1), ruling(self.first, 1)])))

    def test_kinds_are_separate_and_ineligible_reports_ignored(self):
        self.h.add(report("security", "REWORK", OLD), who="stranger")
        self.h.add(report("security", "REWORK", OLD), edited=True)
        self.assertIsNone(self.problem(report("security", "APPROVE")))
        self.assertIsNotNone(self.problem(report("code", "APPROVE")))

    def test_an_approve_may_not_leave_an_earlier_finding_blocking(self):
        # Security review B1 of PR 530: an unresolved, blocking ruling contradicts an APPROVE.
        for verdict in ("not fixed", "partly fixed"):
            with self.subTest(verdict=verdict):
                body = report("code", "APPROVE", rulings=[ruling(self.first, 1), ruling(self.first, 2, verdict)])
                self.assertIn("leaves an earlier finding", self.problem(body))
                h = History()
                h.comments = list(self.h.comments)
                h.add(body)
                self.assertEqual(rp.uncounted_approvals(h.comments, can_write), {1})
        deferred = report("code", "APPROVE", rulings=[ruling(self.first, 1),
                                                       ruling(self.first, 2, "not fixed", "Medium", "deferrable")])
        self.assertIsNone(self.problem(deferred))

    def test_a_rework_keeps_a_still_blocking_earlier_id_open(self):
        # Security review B1 of PR 530: a REWORK that leaves an id unresolved and blocking does not retire it.
        second = self.h.add(report("code", "REWORK", NEW, rulings=[ruling(self.first, 1),
                                                                    ruling(self.first, 2, "partly fixed")]))
        self.assertEqual(sorted(rp.kind_state(self.h.comments, can_write, "code")["open"]),
                         [(self.first, 2), (second, 1)])
        self.assertIn("not exactly", self.problem(report("code", "APPROVE", rulings=[ruling(second, 1)])))
        self.assertIsNone(self.problem(report("code", "APPROVE", rulings=[ruling(second, 1), ruling(self.first, 2)])))

    def test_items_outside_the_rulings_section_are_ignored(self):
        body = report("code", "APPROVE", rulings=[ruling(self.first, 1), ruling(self.first, 2)])
        self.assertIsNone(self.problem(body + "\n### Notes\n" + ruling(self.first, 3)))


class LegacyTest(unittest.TestCase):
    def setUp(self):
        self.h = History()
        self.legacy = self.h.add(marker("code", "REWORK", OLD) + "\nReviewer: codex\nold report")

    def problem(self, body):
        return rp.report_problem(body, self.h.comments, can_write)

    def test_unreconciled_legacy_refuses_any_report(self):
        self.assertIn("reconcile", self.problem(report("code", "APPROVE")))
        self.assertIn("reconcile", self.problem(report("code", "REWORK", rulings=[ruling(self.legacy, 1)])))
        self.assertEqual(rp.kind_state(self.h.comments, can_write, "code")["unresolved"], {self.legacy: OLD})

    def test_reconciliation_assigns_ids(self):
        self.h.add(f"<!-- fnl-review-reconcile source={self.legacy} blocking=2 -->\n- B1: one\n- B2: two")
        self.assertIsNone(self.problem(report("code", "APPROVE", rulings=[ruling(self.legacy, 1), ruling(self.legacy, 2)])))
        self.assertIsNotNone(self.problem(report("code", "APPROVE", rulings=[ruling(self.legacy, 1)])))

    def test_a_zero_blocker_enumeration_leaves_it_unresolved(self):
        # Security review B2 of PR 530: an enumeration names blockers; none named is no reconciliation.
        self.h.add(f"<!-- fnl-review-reconcile source={self.legacy} blocking=0 -->\nnothing blocked")
        self.assertIn("reconcile", self.problem(report("code", "APPROVE")))

    def test_only_the_owner_reconciles(self):
        # Security review B2 of PR 530: write access alone does not enumerate a legacy report's blockers.
        reconcile = f"<!-- fnl-review-reconcile source={self.legacy} blocking=1 -->\n- B1: one"
        approve = report("code", "APPROVE", rulings=[ruling(self.legacy, 1)])
        for checker, who, expected in ((can_write, "bot-reviewer", False), (can_write, "owner", True),
                                       (lambda who: who in WRITERS, "owner", False)):
            with self.subTest(who=who, owner_check=hasattr(checker, "owner")):
                h = History()
                h.comments = list(self.h.comments)
                h.add(reconcile, who=who)
                problem = rp.report_problem(approve, h.comments, checker)
                self.assertIsNone(problem) if expected else self.assertIn("reconcile", problem)

    def test_writer_check_asks_for_the_admin_role(self):
        roles = {"owner": "admin", "bot-reviewer": "write", "visitor": "read"}
        check = rp.writer_check("acme/demo", lambda repo, who: roles.get(who) in rp.WRITE,
                                lambda repo, who: roles.get(who) == rp.OWNER)
        self.assertEqual([check(who) for who in roles], [True, True, False])
        self.assertEqual([check.owner(who) for who in roles], [True, False, False])

    def test_malformed_conflicting_or_ineligible_reconciliations_leave_it_unresolved(self):
        for bodies, who, edited in (
            ([f"<!-- fnl-review-reconcile source={self.legacy} blocking=2 -->\n- B1: one"], "owner", False),
            ([f"<!-- fnl-review-reconcile source={self.legacy} blocking=1 -->\n- B1: one\n- note"], "owner", False),
            ([f"<!-- fnl-review-reconcile source={self.legacy} blocking=1 -->\n- B1: one",
              f"<!-- fnl-review-reconcile source={self.legacy} blocking=2 -->\n- B1: one\n- B2: two"], "owner", False),
            ([f"<!-- fnl-review-reconcile source={self.legacy} blocking=1 -->\n- B1: one"], "stranger", False),
            ([f"<!-- fnl-review-reconcile source={self.legacy} blocking=1 -->\n- B1: one"], "owner", True),
        ):
            with self.subTest(bodies=bodies, who=who, edited=edited):
                h = History()
                h.comments = list(self.h.comments)
                for body in bodies:
                    h.add(body, who=who, edited=edited)
                self.assertIn("reconcile", rp.report_problem(report("code", "APPROVE"), h.comments, can_write))

    def test_uncounted_approvals_are_listed(self):
        self.h.add(report("code", "APPROVE"))
        self.assertEqual(rp.uncounted_approvals(self.h.comments, can_write), {1})


class StopTest(unittest.TestCase):
    def stops(self, h, kind="code", head=HEAD):
        return [rp.stop_line(kind, stop) for stop in rp.due_stops(h.comments, can_write, kind, head)]

    def test_rounds_and_attempts_by_kind(self):
        h = History()
        one = h.add(report("code", "REWORK", OLD, blockers=2))
        h.add(report("security", "APPROVE", OLD))
        h.add(report("code", "REWORK", OLD, rulings=[ruling(one, 1), ruling(one, 2)]))
        self.assertEqual(rp.review_rounds(h.comments, can_write, "code"), [OLD])
        self.assertEqual(len(rp.attempts(h.comments, can_write, "code")), 2)
        self.assertEqual(rp.review_rounds(h.comments, can_write, "security"), [OLD])
        self.assertEqual(rp.review_rounds(h.comments, can_write, "ui"), [])

    def test_docs_uses_docs_and_code_markers(self):
        h = History()
        h.add(report("code", "REWORK", OLD))
        h.add(report("code", "REWORK", HEAD, rulings=[ruling(101)]))
        self.assertEqual(rp.review_rounds(h.comments, can_write, "docs"), [OLD, HEAD])
        self.assertEqual(rp.review_rounds(h.comments, can_write, "code"), [OLD, HEAD])
        self.assertEqual(self.stops(h, "docs"), [f"stop due: docs attempt 1 1 blocking, attempt 2 1 blocking checkpoint=docs:102"])

    def test_code_serves_docs_only_while_docs_has_no_open_findings(self):
        # Code review B3 of PR 530: as `docs_verdict`, a code marker cannot serve docs while docs has open ids, so it
        # neither resets the docs trend nor counts as a docs round.
        h = History()
        h.add(report("docs", "REWORK", OLD))
        h.add(report("code", "APPROVE", NEW))
        h.add(report("docs", "REWORK", HEAD, rulings=[ruling(101, 1, "not fixed")]))
        self.assertEqual(rp.review_rounds(h.comments, can_write, "docs"), [OLD, HEAD])
        self.assertEqual([a["kind"] for a in rp.attempts(h.comments, can_write, "docs")], ["docs", "docs"])
        self.assertEqual(self.stops(h, "docs"),
                         ["stop due: docs attempt 1 1 blocking, attempt 2 1 blocking checkpoint=docs:103"])
        h.add(report("docs", "APPROVE", HEAD, rulings=[ruling(101, 1), ruling(103, 1)]))
        self.assertEqual([a["kind"] for a in rp.attempts(h.comments, can_write, "docs")],
                         ["docs", "code", "docs", "docs"])

    def test_shrinking_count_fires_no_stop_and_stalled_count_does(self):
        h = History()
        one = h.add(report("code", "REWORK", OLD, blockers=3))
        two = h.add(report("code", "REWORK", NEW, blockers=2, rulings=[ruling(one, k) for k in (1, 2, 3)]))
        self.assertEqual(self.stops(h, head=NEW), [])
        h.add(report("code", "REWORK", HEAD, blockers=2, rulings=[ruling(two, k) for k in (1, 2)]))
        self.assertEqual(self.stops(h), ["stop due: code attempt 2 2 blocking, attempt 3 2 blocking checkpoint=code:103"])

    def test_unknown_count_on_either_side_fires(self):
        for first, second in ((marker("code", "REWORK", OLD), report("code", "REWORK", blockers=1)),
                              (report("code", "REWORK", OLD, blockers=3), marker("code", "REWORK"))):
            with self.subTest(first=first[:60]):
                h = History()
                h.add(first)
                h.add(second)
                self.assertEqual(len(self.stops(h)), 1)
                self.assertIn("unknown blocking", self.stops(h)[0])

    def test_sticky_after_approval_and_cleared_by_a_new_head(self):
        h = History()
        one = h.add(report("code", "REWORK", HEAD, blockers=1))
        two = h.add(report("code", "REWORK", HEAD, blockers=1, rulings=[ruling(one)]))
        h.add(report("code", "APPROVE", HEAD, rulings=[ruling(two)]))
        self.assertEqual(self.stops(h), ["stop due: code attempt 1 1 blocking, attempt 2 1 blocking checkpoint=code:102"])
        self.assertEqual(self.stops(h, head=NEW), [])

    def test_rework_after_approve_at_a_new_head_starts_a_new_trend(self):
        h = History()
        h.add(report("code", "REWORK", OLD, blockers=1))
        h.add(report("code", "APPROVE", OLD, rulings=[ruling(101)]))
        h.add(report("code", "REWORK", HEAD, blockers=2))
        self.assertEqual(self.stops(h), [])

    def test_third_rework_attempt_at_one_head_fires_whatever_came_before(self):
        h = History()
        h.add(report("code", "REWORK", HEAD, blockers=2))
        h.add(report("code", "APPROVE", HEAD, rulings=[ruling(101, 1), ruling(101, 2)]))
        h.add(report("code", "REWORK", HEAD, blockers=1))
        self.assertEqual(self.stops(h), ["stop due: code attempt 2 0 blocking, attempt 3 1 blocking checkpoint=code:103"])

    def test_same_head_retry_with_a_lower_count_fires_only_at_the_third(self):
        h = History()
        h.add(report("code", "REWORK", HEAD, blockers=3))
        h.add(report("code", "REWORK", HEAD, blockers=2, rulings=[ruling(101, k) for k in (1, 2, 3)]))
        self.assertEqual(self.stops(h), [])

    def test_distinct_stops_by_kind(self):
        h = History()
        for kind in ("code", "security"):
            h.add(report(kind, "REWORK", HEAD, blockers=1))
        h.add(report("code", "REWORK", HEAD, blockers=1, rulings=[ruling(101)]))
        h.add(report("security", "REWORK", HEAD, blockers=1, rulings=[ruling(102)]))
        self.assertEqual([s["checkpoint"] for s in rp.stops(h.comments, can_write, "code")], ["code:103"])
        self.assertEqual([s["checkpoint"] for s in rp.stops(h.comments, can_write, "security")], ["security:104"])

    def test_attempts_order_by_creation_time(self):
        h = History()
        h.add(report("code", "REWORK", OLD, blockers=1), at="2026-12-01T03:00:00Z")
        h.add(report("code", "REWORK", HEAD, blockers=2), at="2026-12-01T01:00:00Z")
        self.assertEqual(rp.review_rounds(h.comments, can_write, "code"), [HEAD, OLD])


class RoundTwoTest(unittest.TestCase):
    """Round-2 blockers of PR 530: code 7574116769#B1, security 7574119815#B1..B4."""

    def test_an_enumeration_counts_only_for_reports_after_it(self):
        # Code and security review B1: an APPROVE posted before the owner's enumeration stays uncounted, and a later
        # report must rule on the enumerated ids.
        h = History()
        legacy = h.add(marker("code", "REWORK", OLD) + "\nReviewer: codex\nold report")
        h.add(report("code", "APPROVE", rulings=[ruling(legacy, 1)]))
        h.add(f"<!-- fnl-review-reconcile source={legacy} blocking=1 -->\n- B1: one")
        self.assertEqual(rp.uncounted_approvals(h.comments, can_write), {1})
        self.assertEqual(list(rp.kind_state(h.comments, can_write, "code")["open"]), [(legacy, 1)])
        h.add(report("code", "APPROVE", rulings=[ruling(legacy, 1)]))
        self.assertEqual(rp.uncounted_approvals(h.comments, can_write), {1})
        self.assertEqual(rp.kind_state(h.comments, can_write, "code")["open"], {})

    def test_a_rework_counts_its_still_blocking_earlier_findings(self):
        # Security review B2: 4.3 puts every still-blocking earlier finding among the numbered blockers.
        h = History()
        first = h.add(report("code", "REWORK", OLD, blockers=2))
        both = [ruling(first, 1, "not fixed"), ruling(first, 2, "partly fixed")]
        self.assertIn("fewer blockers", rp.report_problem(report("code", "REWORK", blockers=1, rulings=both),
                                                          h.comments, can_write))
        self.assertIsNone(rp.report_problem(report("code", "REWORK", blockers=2, rulings=both), h.comments, can_write))
        h.add(report("code", "REWORK", blockers=1, rulings=both))
        self.assertEqual([a["count"] for a in rp.attempts(h.comments, can_write, "code")], [2, None])
        self.assertEqual(len(rp.kind_state(h.comments, can_write, "code")["open"]), 3)

    def test_indented_or_tabbed_blocking_entries_are_not_hidden(self):
        # Security review B3: a top-level entry with up to 3 leading spaces or a tab after its marker is a visible
        # blocking entry, so it must be a valid numbered finding; nested detail stays out.
        rework = report("code", "REWORK", blockers=1)
        for extra in (" - B2: indented", "-\tB2: tabbed", " * note", " 1. numbered", "   - B2: indented"):
            with self.subTest(extra=extra):
                approve = report("code", "APPROVE") + "\n### Blocking findings\n" + extra
                self.assertIsNone(rp.blocking_count("APPROVE", approve))
                if extra.startswith("   "):
                    continue  # after `- B1: ...` an entry at the item's content column is nested (CommonMark)
                body = rework.replace("- B1: finding 1", "- B1: finding 1\n\n" + extra)
                self.assertIsNone(rp.blocking_count("REWORK", body))
        self.assertIsNone(rp.blocking_count("APPROVE", report("code", "APPROVE") + "\n  ### Blocking findings\n- B1: x"))
        nested = rework.replace("- B1: finding 1", "- B1: finding 1\n  - detail\n\n  more detail\n\t- tabbed detail")
        self.assertEqual(rp.blocking_count("REWORK", nested), 1)

    def test_different_assignments_of_the_same_ids_are_ambiguous(self):
        # Security review B4: the same ids with different findings are no agreement.
        h = History()
        legacy = h.add(marker("code", "REWORK", OLD) + "\nReviewer: codex\nold report")
        h.add(f"<!-- fnl-review-reconcile source={legacy} blocking=1 -->\n- B1: one finding")
        h.add(f"<!-- fnl-review-reconcile source={legacy} blocking=1 -->\n- B1: another finding")
        self.assertIn("reconcile", rp.report_problem(report("code", "APPROVE", rulings=[ruling(legacy, 1)]),
                                                     h.comments, can_write))
        h = History()
        legacy = h.add(marker("code", "REWORK", OLD) + "\nReviewer: codex\nold report")
        h.add(f"<!-- fnl-review-reconcile source={legacy} blocking=1 -->\n- B1: one finding")
        h.add(f"<!-- fnl-review-reconcile source={legacy} blocking=1 -->\n- B1: one finding")
        self.assertIsNone(rp.report_problem(report("code", "APPROVE", rulings=[ruling(legacy, 1)]),
                                            h.comments, can_write))


if __name__ == "__main__":
    unittest.main()
