"""Tests for skills/review-gate/scripts/merge_check.py: --independent."""

import json
import sys
import unittest
from unittest.mock import patch

from tests.merge_check_fixture import (
    BASE, HEAD, OLD, SCRIPT, WRITERS, comment, fam, marker, mc, pr, report, reviewed, ruling, run)


class IndependentMergeTest(unittest.TestCase):
    """docs/specs/routing-resolver.md decision 9: the family a counted marker names, with its posting record."""

    def evaluate(self, families, data=None):
        return mc.evaluate(data or pr(), lambda who: who in WRITERS, adopted=False,
                           independent=True, families=families)

    def test_subagent_marker_requires_an_independent_host_and_matching_posted_evidence(self):
        from tests.test_review_route import records
        import review_route
        model = "gpt-6.3-astra"
        data = pr(comments=[comment(marker("code", "APPROVE") + f"\nReviewer: codex model={model}", cid=5)])
        start = dict(event="start", id="sub", kind="review", agent="subagent", coordinator="codex",
                     install="codex", quota="codex", model=model, review_kinds=["code"])
        finish = dict(event="finish", id="sub", outcome="accepted", reviewed_head=HEAD, review_posted=True,
                      review_comments=[5], actual_model=model)
        for author, change, want in (("claude", {}, True), ("codex", {}, False),
                                     ("claude", {"actual_model": "gpt-6.2-sol"}, False),
                                     ("claude", {"reviewed_head": OLD}, False),
                                     ("claude", {"review_posted": False}, False)):
            with self.subTest(author=author, change=change), \
                    patch.object(review_route, "read_ledger", return_value=records(start, {**finish, **change})), \
                    patch.object(review_route, "author_evidence", return_value=((author,), {author: (1, True)})):
                families = mc.independent_families(data)
                ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, independent=True,
                                        families=families, required={"code"})
                self.assertEqual(ok, want, lines)

    def test_both_other_family_markers_pass_even_with_shared_login(self):
        for author, reviewer in (("claude", "codex"), ("codex", "antigravity"), ("antigravity", "claude")):
            with self.subTest(author=author, reviewer=reviewer):
                ok, lines = self.evaluate(fam(author, posted={reviewer}), pr(comments=reviewed(reviewer)))
                self.assertTrue(ok, lines)
                self.assertIn(f"ok    independent code review: different family ({reviewer})", lines)

    def test_a_marker_counts_only_for_a_kind_its_dispatch_was_routed_for(self):
        # docs/specs/review-scope.md I6: one dispatch may post several kinds, each marker only for its own kind.
        data = pr(comments=reviewed("codex"))
        for routed, ok in ((frozenset({"code", "security"}), True), (None, True), (frozenset({"code"}), False),
                           (frozenset(), False)):
            with self.subTest(routed=routed):
                families = {**fam("claude", posted={"codex"}), "kinds_of": lambda dispatch: routed}
                passed, lines = self.evaluate(families, data)
                self.assertEqual(passed, ok, lines)
                if not ok:
                    self.assertIn("BLOCK independent security review: the codex dispatch that recorded it was not "
                                  "routed for security", lines)
        # The literal marker kind decides (code review B1 of PR 552): a docs-only dispatch never backs a code marker.
        self.assertEqual(mc.tied({**fam(posted={"codex"}), "kinds_of": lambda d: frozenset({"code"})}, 5, "codex",
                                 "Reviewer: codex", kind="docs")[1],
                         "the codex dispatch that recorded it was not routed for docs")
        self.assertEqual(mc.tied({**fam(posted={"codex"}), "kinds_of": lambda d: frozenset({"docs"})}, 5, "codex",
                                 "Reviewer: codex", kind="code")[1],
                         "the codex dispatch that recorded it was not routed for code")

    def test_a_code_marker_serves_docs_only_from_a_dispatch_routed_for_code(self):
        # Code review B1 of PR 552: on a docs-only pull request the code marker that serves docs is checked as code.
        code = comment(marker("code", "APPROVE") + "\nReviewer: codex\nreport", cid=5, at="2026-11-02T02:00:00Z")
        docs = comment(marker("docs", "APPROVE") + "\nReviewer: codex\nreport", cid=6, at="2026-11-02T01:00:00Z")

        def run(comments, routed):
            families = {**fam("claude", posted={"codex"}), "kinds_of": lambda dispatch: routed[dispatch]}
            return mc.evaluate(pr(comments=comments), lambda who: who in WRITERS, adopted=False, independent=True,
                               families=families, required={"docs"})
        ok, lines = run([code], {"d-codex-5": frozenset({"docs"})})
        self.assertFalse(ok, lines)
        # Nothing survives the filter, so the refused marker is reported (owner decisions, 11/12/2026).
        self.assertIn("BLOCK independent docs review: the codex dispatch that recorded it was not routed for code", lines)
        self.assertTrue(run([code], {"d-codex-5": frozenset({"code"})})[0])
        # A newer code marker from a docs-only dispatch does not shadow the docs marker its own dispatch was routed for.
        ok, lines = run([docs, code], {"d-codex-5": frozenset({"docs"}), "d-codex-6": frozenset({"docs"})})
        self.assertTrue(ok, lines)
        # A docs marker from a dispatch routed for code only does not count.
        self.assertFalse(run([docs], {"d-codex-6": frozenset({"code"})})[0])

    def test_either_same_family_marker_refuses(self):
        for code, security in (("codex", "codex"), ("codex", "claude"), ("claude", "codex")):
            ok, lines = self.evaluate(fam("codex", posted={code, security}), pr(comments=reviewed(code, security)))
            self.assertFalse(ok)
            self.assertTrue(any("same family" in line for line in lines), lines)

    def test_every_author_family_is_excluded(self):
        ok, lines = self.evaluate(fam("claude", "codex", posted={"codex"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK independent code review: same family as the pull request author", lines)
        self.assertTrue(self.evaluate(fam("claude", "antigravity", posted={"codex"}))[0])

    def test_a_higher_model_of_the_author_family_counts(self):
        # docs/specs/higher-model-reviews.md
        def run(model, ranks=None, recorded="same", kind="security", authors=("claude",), family="claude"):
            other = {"code": "security", "security": "code"}[kind]
            mine = comment(marker(kind, "APPROVE") + f"\nReviewer: {family}" + (f" model={model}" if model else ""), cid=1)
            data = pr(comments=[mine, comment(marker(other, "APPROVE") + "\nReviewer: antigravity", cid=2)])
            families = {"authors": authors, "posted": {family, "antigravity"}, "reviews": {
                (1, family): (model if recorded == "same" else recorded, "d-1"), (2, "antigravity"): (None, "d-2")}}
            return self.evaluate({**families, **({"ranks": {family: ranks}} if ranks else {})}, data)
        opus, sonnet, fable, sol = (3, True), (2, True), (4, True), (3, True)
        for model, ranks, authors, family in (
                ("claude-fable-5-2", opus, ("claude",), "claude"), ("claude-mythos-5-2", opus, ("claude", "codex"), "claude"),
                ("claude-opus-5-5", sonnet, ("claude",), "claude"), ("gpt-6.2-astra", sol, ("codex",), "codex"),
                # The author's model is not recorded: Fable and Mythos only.
                ("claude-fable-5-2", None, ("claude",), "claude"), ("claude-mythos-5-2", (3, False), ("claude",), "claude")):
            for kind in ("code", "security"):
                ok, lines = run(model, ranks, kind=kind, authors=authors, family=family)
                self.assertTrue(ok, lines)
                self.assertIn(f"ok    independent {kind} review: higher model of the author's family ({model})", lines)
        refused = [run("claude-opus-5-5", opus), run("claude-sonnet-5-5", opus), run("claude-fable-5-2", fable),
                   run("claude-mythos-5-2", (4, False)), run("claude-opus-5-5"), run("claude-opus-5-5", (2, False)),
                   run("fable", opus), run("claude-fable-5-2x", opus), run("claude-fable-5-2", opus, recorded=None),
                   run(None, opus, recorded="claude-fable-5-2"), run("gpt-6.2-astra", authors=("codex",), family="codex")]
        for ok, lines in refused:
            self.assertFalse(ok)
            # A dispatch that observed no model backs no model= field (decision-matrix.md part E8).
            self.assertTrue(any(line.endswith(("same family as the pull request author", "reported no model"))
                                for line in lines), lines)
        self.assertFalse(run("claude-fable-5-2", opus, recorded="claude-opus-5-5")[0])

    def test_a_higher_model_counts_for_docs_and_ui_reviews(self):
        for model, want in (("claude-fable-5-2", True), ("claude-opus-5-5", False)):
            comments = [comment(marker(kind, "APPROVE") + f"\nReviewer: claude model={model}", cid=number)
                        for number, kind in enumerate(("docs", "ui"), 1)]
            families = {"authors": ("claude",), "posted": {"claude"}, "ranks": {"claude": (3, True)},
                        "reviews": {(number, "claude"): (model, "d-1") for number in (1, 2)}}
            ok, lines = mc.evaluate(pr(comments=comments), lambda who: who in WRITERS, adopted=False,
                                    independent=True, families=families, required={"docs", "ui"})
            self.assertEqual(ok, want, lines)

    def test_an_ambiguous_model_field_refuses(self):
        # Round-4 review of PR 418: one valid `model=` field or none; a malformed or repeated one refuses.
        for second in ("Reviewer: codex model=a model=b", "Reviewer: codex model=", "Reviewer: codex model=-x",
                       "Reviewer: codex;model=a model=b", "Reviewer: codex \tmodel=a model=b"):
            with self.subTest(second=second):
                data = pr(comments=[comment(marker("code", "APPROVE") + "\n" + second),
                                    comment(marker("security", "APPROVE") + "\nReviewer: codex")])
                ok, lines = self.evaluate(fam("claude", posted={"codex"}), data)
                self.assertFalse(ok)
                self.assertIn("BLOCK independent code review: its model= field is malformed or repeated", lines)
        self.assertEqual(mc.marker_model("Reviewer: codex model=GPT-6.2"), ("gpt-6.2", None))
        self.assertEqual(mc.marker_model("Reviewer: codex"), (None, None))
        # Round-5 review of PR 418: a field after a semicolon or a tab is read, so a differing model blocks.
        for second in ("Reviewer: codex;model=gpt-z", "Reviewer: codex \tmodel=gpt-z", "Reviewer: codex,model=gpt-z"):
            with self.subTest(second=second):
                self.assertEqual(mc.marker_model(second), ("gpt-z", None))
                data = pr(comments=[comment(marker("code", "APPROVE") + "\n" + second),
                                    comment(marker("security", "APPROVE") + "\nReviewer: codex")])
                cid = mc.comment_id(data["comments"][0])
                families = {"authors": ("claude",), "posted": {"codex"},
                            "reviews": {(cid, "codex"): ("gpt-x", "r1"),
                                        (mc.comment_id(data["comments"][1]), "codex"): (None, "r2")}}
                ok, lines = self.evaluate(families, data)
                self.assertFalse(ok)
                self.assertIn("BLOCK independent code review: the codex dispatch that recorded it ran another model",
                              lines)

    def test_a_marker_counts_only_with_its_own_recorded_comment(self):
        # Round-3 review of PR 418: a dispatch that recorded the code comment does not back the security comment.
        data = pr(comments=reviewed("codex"))
        code, security = (mc.comment_id(c) for c in data["comments"])
        families = {"authors": ("claude",), "posted": {"codex"}, "reviews": {(code, "codex"): ("synthetic", "r1")}}
        ok, lines = self.evaluate(families, data)
        self.assertFalse(ok)
        self.assertIn("ok    independent code review: different family (codex)", lines)
        self.assertIn("BLOCK independent security review: no accepted codex review dispatch at this head in the local "
                      "ledger for this marker", lines)
        families["reviews"][(security, "codex")] = ("synthetic", "r1")  # the model the marker names
        self.assertTrue(self.evaluate(families, data)[0])
        other = pr(comments=[data["comments"][0], comment(marker("security", "APPROVE") + "\nReviewer: codex model=gpt-z")])
        families["reviews"] = {(code, "codex"): ("synthetic", "r1"), (mc.comment_id(other["comments"][1]), "codex"): ("gpt-y", "r2")}
        ok, lines = self.evaluate(families, other)
        self.assertFalse(ok)
        self.assertIn("BLOCK independent security review: the codex dispatch that recorded it ran another model", lines)

    def test_the_marker_and_the_posting_record_must_agree(self):
        # AC6: the named family needs an accepted review dispatch of that family at the head.
        ok, lines = self.evaluate(fam("claude", posted={"antigravity"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK independent code review: no accepted codex review dispatch at this head in the local "
                      "ledger for this marker", lines)
        for second in ("report", "", "Reviewer: Codex", "Reviewer: \u0441odex", "Reviewer: codexx",
                       "reviewer: codex", " Reviewer: codex"):
            with self.subTest(second=second):
                data = pr(comments=[comment(marker(kind, "APPROVE") + "\n" + second) for kind in ("code", "security")])
                ok, lines = self.evaluate(fam("claude", posted={"codex"}), data)
                self.assertFalse(ok)
                self.assertTrue(any("names no reviewing family" in line for line in lines), lines)
        for second in ("Reviewer: codex", "Reviewer: codex model=x", "Reviewer: codex; note", "Reviewer: codex (note)"):
            with self.subTest(second=second):
                self.assertEqual(mc.reviewer_family(second), "codex")

    def test_a_relayed_comment_counts_for_no_kind_and_is_named_in_one_line(self):
        for second in ("Reviewer: codex; relayed by claude", "Reviewer: codex (Relay)"):
            for kinds in (("code", "security", "ui"), ("docs",)):
                for independent in (False, True):
                    with self.subTest(second=second, kinds=kinds, independent=independent):
                        data = pr(comments=[comment(marker(kind, "APPROVE") + "\n" + second) for kind in kinds])
                        ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, independent=independent,
                                                families=fam("claude", posted={"codex"}), required=set(kinds))
                        self.assertFalse(ok)
                        for kind in kinds:
                            self.assertIn(f"BLOCK {kind} review: no counted verdict for this head", lines)
                        self.assertEqual([line for line in lines if "relayed" in line], [
                            f"note  relayed reviews do not count ({', '.join(kinds)}): the family that wrote a review posts it"])
        own = [comment(marker(kind, "APPROVE") + "\nReviewer: codex") for kind in ("code", "security")]
        ok, lines = mc.evaluate(pr(comments=own), lambda who: who in WRITERS, adopted=False)
        self.assertTrue(ok, lines)
        self.assertFalse([line for line in lines if "relayed" in line])

    def test_a_required_ui_review_needs_an_independent_reviewer(self):
        # Security review of PR 418: every required kind, ui included, is checked for independence.
        ui = lambda second: comment(marker("ui", "APPROVE") + "\n" + second)
        def run_ui(second, families):
            return mc.evaluate(pr(comments=reviewed("codex") + [ui(second)]), lambda who: who in WRITERS,
                               adopted=False, independent=True, families=families,
                               required={"code", "security", "ui"})
        ok, lines = run_ui("Reviewer: antigravity model=synthetic", fam("claude", posted={"codex", "antigravity"}))
        self.assertTrue(ok, lines)
        self.assertIn("ok    independent ui review: different family (antigravity)", lines)
        for second, families in (("report", fam("claude", posted={"codex"})),
                                 ("Reviewer: antigravity model=x", fam("claude", posted={"codex"})),
                                 ("Reviewer: claude model=x", fam("claude", posted={"codex", "claude"}))):
            with self.subTest(second=second):
                ok, lines = run_ui(second, families)
                self.assertFalse(ok)
                self.assertTrue(any(line.startswith("BLOCK independent ui review") for line in lines), lines)

    def test_unknown_family_refuses_and_normal_gate_is_unchanged(self):
        for families in (None, {}, fam(), {"authors": ("unknown",), "posted": set()}, {"authors": ("codex",)},
                         dict(author="codex", code="claude", security="claude")):
            self.assertFalse(self.evaluate(families)[0])
        self.assertTrue(run(pr())[0])

    def test_independence_never_replaces_current_head_reviews_or_checks(self):
        families = fam("claude", posted={"codex"})
        self.assertTrue(self.evaluate(families)[0])
        self.assertFalse(self.evaluate(families, pr(comments=[]))[0])
        self.assertFalse(self.evaluate(families, pr(checks=[]))[0])
        self.assertFalse(self.evaluate(families, pr(comments=[comment(marker("code", "APPROVE", OLD) + "\nReviewer: codex"),
                                                            reviewed("codex")[1]]))[0])

    def test_cli_flag_prints_no_merge_ok_on_same_or_unknown_family(self):
        import contextlib
        import io
        for families, status in ((None, 1), (fam("codex", posted={"codex"}), 1), (fam("claude", posted={"codex"}), 0)):
            output = io.StringIO()
            with patch.object(mc, "gh", return_value=json.dumps(pr())), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "permission", return_value=True), \
                 patch.object(mc, "independent_families", return_value=families), \
                 patch.object(mc, "away_receipt", return_value=False) as receipt, \
                 patch.object(mc, "auto_merge_setting", return_value=("off", "user")), \
                 contextlib.redirect_stdout(output):
                actual = mc.main(["7", "--repo", "acme/demo", "--independent"])
            self.assertEqual(actual, status, output.getvalue())
            self.assertEqual("MERGE OK" in output.getvalue(), status == 0)
            # Only MERGE OK with --independent records a receipt for the away lease.
            if status == 0:
                receipt.assert_called_once_with("acme/demo", "7", pr()["headRefOid"])
            else:
                receipt.assert_not_called()

    def test_merge_ok_prints_the_receipt_line_only_when_one_was_recorded(self):
        import contextlib
        import io
        families = fam("claude", posted={"codex"})
        for recorded in (True, False):
            output = io.StringIO()
            with patch.object(mc, "gh", return_value=json.dumps(pr())), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "permission", return_value=True), \
                 patch.object(mc, "independent_families", return_value=families), \
                 patch.object(mc, "away_receipt", return_value=recorded), \
                 patch.object(mc, "auto_merge_setting", return_value=("on", "project")) as effective, \
                 patch.object(mc, "away_covered", return_value=False), \
                 contextlib.redirect_stdout(output):
                self.assertEqual(mc.main(["7", "--repo", "acme/demo", "--independent"]), 0)
            self.assertEqual("receipt: recorded for the away lease" in output.getvalue(), recorded)
            self.assertEqual("note  auto-merge:" in output.getvalue(), not recorded)
            self.assertEqual(effective.call_count, 0 if recorded else 1)

    def test_away_receipt_names_the_casefolded_target_and_fails_closed(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import away_lease
        with patch.object(away_lease, "record_merge_ok", return_value=True) as record:
            self.assertTrue(mc.away_receipt("Acme/Demo.GIT", "7", "c" * 40))
        self.assertEqual(record.call_args.args[:3], ("github.com/acme/demo", 7, "c" * 40))
        with patch.object(away_lease, "record_merge_ok", side_effect=OSError("disk")):
            self.assertFalse(mc.away_receipt("acme/demo", "7", "c" * 40))
        with patch.object(away_lease, "live_lease", return_value=None):
            self.assertFalse(away_lease.record_merge_ok("github.com/acme/demo", 7, "c" * 40, 1.0))

    def test_verified_base_merges_leave_authorship_only_where_review_carry_applies(self):
        # Owner decision, 09/12/2026: the walk that lets a review carry also tells which merges add no author family;
        # with --fallback-family or for an author without write access nothing carries, so no merge is left out.
        import contextlib
        import io
        for options, author, walks in (([], "owner", True), (["--fallback-family", "codex"], "owner", False),
                                       ([], "outsider", False)):
            with self.subTest(options=options, author=author), \
                 patch.object(mc, "gh", return_value=json.dumps(pr(author=author))), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "permission", side_effect=lambda repo, who: who in WRITERS), \
                 patch.object(mc, "independent_families", return_value=None) as families, \
                 patch.object(mc, "carry_heads", return_value=([HEAD, OLD], None)) as walk, \
                 patch.object(mc, "away_receipt", return_value=False), \
                 contextlib.redirect_stdout(io.StringIO()):
                mc.main(["7", "--repo", "acme/demo", "--independent", *options])
                carry = families.call_args.kwargs.get("carry")
                self.assertEqual(carry is not None, walks)
                if walks:
                    self.assertEqual(carry(), ([HEAD, OLD], None))
                    self.assertEqual(carry(), ([HEAD, OLD], None))
                    walk.assert_called_once()  # one walk serves the authorship and the carried reviews
        sys.path.insert(0, str(SCRIPT.parent))
        import review_route
        data = dict(pr(), baseRefOid=BASE)
        with patch.object(review_route, "read_ledger", return_value="SNAPSHOT"), \
             patch.object(review_route, "author_evidence", return_value=(("codex",), {})) as authors, \
             patch.object(review_route, "posted_reviews", return_value={}):
            mc.independent_families(data, carry=lambda: ([HEAD, OLD], None))
            self.assertEqual(authors.call_args.kwargs, dict(base=BASE, head=HEAD, carried=[HEAD, OLD]))
            mc.independent_families(data, carry=lambda: ([HEAD], "reason"))
            self.assertEqual(authors.call_args.kwargs, dict(base=BASE, head=HEAD, carried=[HEAD]))

    def test_resolver_reads_the_ledger_never_a_routing_pick(self):
        # AC6: the answer comes from the author families and the posting records alone, so a quota reading or a role
        # change between two runs cannot change the verdict for an unchanged comment.
        sys.path.insert(0, str(SCRIPT.parent))
        import review_route
        data = dict(pr(), baseRefOid=BASE)
        # Round 15 of PR 418: both checks read one ledger snapshot.
        snapshot = patch.object(review_route, "read_ledger", return_value="SNAPSHOT")
        snapshot.start()
        self.addCleanup(snapshot.stop)
        # `posted_reviews` keys each review by its dispatch's evidence family itself (decision-matrix.md E8), from
        # the same snapshot, so the gate reads no ledger record of its own.
        with patch.object(review_route, "ledger_records", side_effect=AssertionError("re-read the ledger")), \
             patch.object(review_route, "author_evidence", return_value=(("codex",), {"codex": (3, True)})) as authors, \
             patch.object(review_route, "posted_reviews", return_value={(5, "claude"): (None, "r1")}) as posted, \
             patch.object(review_route, "route", side_effect=AssertionError("routing is not evidence")), \
             patch.object(review_route, "review_states", side_effect=AssertionError("quota is not evidence")):
            answer = mc.independent_families(data)
            reviews_at = answer.pop("reviews_at")
            self.assertTrue(callable(answer.pop("kinds_of")))  # routed kinds, read from the same snapshot
            self.assertTrue(callable(answer.pop("subagent_of")))
            exception_of = answer.pop("exception_of")  # owner exceptions (review-scope.md D) read the same snapshot
            self.assertEqual(answer, {"authors": ("codex",), "ranks": {"codex": (3, True)}, "posted": {"claude"},
                                      "reviews": {(5, "claude"): (None, "r1")}})
            self.assertEqual(authors.call_args.kwargs, dict(base=BASE, head=HEAD, carried=()))
            self.assertEqual(authors.call_args.args[1], "SNAPSHOT")
            posted.assert_called_once_with(HEAD, "SNAPSHOT")
            reviews_at(OLD)  # a carried marker reads the same snapshot at the head it names
            posted.assert_called_with(OLD, "SNAPSHOT")
            with patch.object(review_route, "dispatch_exception", return_value=None) as excepted:
                self.assertIsNone(exception_of("d1"))
            excepted.assert_called_once_with("d1", "SNAPSHOT")
        with patch.object(review_route, "author_evidence", side_effect=ValueError("unverified ledger author")):
            self.assertIsNone(mc.independent_families(data))
        for answer in ((), ("gemini",)):
            with patch.object(review_route, "author_evidence", return_value=(answer, {})), \
                    patch.object(review_route, "posted_reviews", return_value={}):
                self.assertIsNone(mc.independent_families(data))
        with patch.object(review_route, "author_evidence", return_value=(("codex",), {})), \
                patch.object(review_route, "posted_reviews", side_effect=OSError("ledger")):
            self.assertIsNone(mc.independent_families(data))


class EligibilityFirstTest(unittest.TestCase):
    """Owner decisions, 11/12/2026: one selection filters every candidate marker by every eligibility rule, then picks
    the latest eligible one; an ineligible marker never displaces, retires or stops the carry of an eligible one."""

    def gate(self, comments, posted, routed=None, required=("docs",), carried=False):
        """`posted`: {comment id: family} recorded by its own dispatch; `routed`: {comment id: kinds} (else legacy)."""
        reviews = {(cid, family): ("synthetic", f"d{cid}") for cid, family in posted.items()}
        kinds = {f"d{cid}": frozenset(value) for cid, value in (routed or {}).items()}
        families = {"authors": ("claude",), "posted": set(posted.values()), "reviews": reviews,
                    "reviews_at": lambda head: reviews, "kinds_of": lambda dispatch: kinds.get(dispatch)}
        return mc.evaluate(pr(comments=comments), lambda who: who in WRITERS, adopted=False, independent=True,
                           families=families, required=set(required),
                           carry=(lambda: ([HEAD, OLD], None)) if carried else None)

    @staticmethod
    def post(cid, kind, verdict, head=HEAD, at="01", rulings=(), reviewer="codex"):
        return comment(report(kind, verdict, head, rulings=rulings, reviewer=reviewer), cid=cid,
                       at=f"2026-11-02T{at}:00:00Z")

    def test_a_pending_approve_never_hides_an_eligible_rework(self):
        # 1 and 2: an eligible code REWORK, then a code APPROVE no dispatch recorded, on a docs floor, blocks; a carried
        # older docs APPROVE changes nothing.
        rework = self.post(11, "code", "REWORK", at="02")
        approve = self.post(12, "code", "APPROVE", at="03", rulings=(ruling(11),))
        old_docs = self.post(10, "docs", "APPROVE", head=OLD, at="01")
        for comments, carried in (([rework, approve], False), ([old_docs, rework, approve], True)):
            with self.subTest(carried=carried):
                ok, lines = self.gate(comments, {10: "codex", 11: "codex"}, carried=carried)
                self.assertFalse(ok, lines)
                self.assertTrue(any(line.startswith("BLOCK docs review: latest verdict is REWORK") for line in lines),
                                lines)

    def test_an_out_of_route_code_approve_leaves_the_carried_docs_approve(self):
        # 3: the current code APPROVE's dispatch was routed for docs only, so it is no candidate and the docs APPROVE
        # at the older head carries.
        comments = [self.post(10, "docs", "APPROVE", head=OLD, at="01"), self.post(12, "code", "APPROVE", at="02")]
        ok, lines = self.gate(comments, {10: "codex", 12: "codex"}, routed={12: {"docs"}}, carried=True)
        self.assertTrue(ok, lines)
        self.assertIn("ok    docs review: APPROVE (2026-11-02T01:00:00Z) at bbbbbbbbbbbb, carried over 1 base merge",
                      lines)

    def test_an_unresolved_current_rework_blocks_an_older_docs_approve(self):
        # 4: a code REWORK no dispatch recorded yet still decides against a docs APPROVE, current or carried.
        rework = self.post(11, "code", "REWORK", at="02")
        for head, carried in ((HEAD, False), (OLD, True)):
            with self.subTest(carried=carried):
                ok, lines = self.gate([self.post(10, "docs", "APPROVE", head=head, at="01"), rework], {10: "codex"},
                                      carried=carried)
                self.assertFalse(ok, lines)
                self.assertTrue(any(line.startswith("BLOCK docs review: latest verdict is REWORK") for line in lines),
                                lines)

    def test_a_newer_ineligible_approve_leaves_the_older_eligible_one(self):
        # 5: on a code floor an author-family APPROVE posted later does not displace the eligible one.
        comments = [self.post(10, "code", "APPROVE", at="01"), self.post(11, "code", "APPROVE", at="02", reviewer="claude")]
        ok, lines = self.gate(comments, {10: "codex", 11: "claude"}, required=("code",))
        self.assertTrue(ok, lines)
        self.assertIn("ok    independent code review: different family (codex)", lines)

    def test_an_ineligible_approve_at_a_newer_head_does_not_stop_carry(self):
        # 6: the walk passes a head whose only marker is ineligible.
        comments = [self.post(10, "code", "APPROVE", head=OLD, at="01"),
                    self.post(11, "code", "APPROVE", at="02", reviewer="claude")]
        ok, lines = self.gate(comments, {10: "codex", 11: "claude"}, required=("code",), carried=True)
        self.assertTrue(ok, lines)
        self.assertIn("ok    code review: APPROVE (2026-11-02T01:00:00Z) at bbbbbbbbbbbb, carried over 1 base merge",
                      lines)

    def test_a_same_family_rework_no_longer_displaces_an_eligible_approve(self):
        # Behavior change (owner decision, 11/12/2026): a REWORK known to be ineligible, here by an author family, is
        # dropped; a REWORK no dispatch recorded yet still blocks.
        approve = self.post(10, "code", "APPROVE", at="01")
        ok, lines = self.gate([approve, self.post(11, "code", "REWORK", at="02", reviewer="claude")],
                              {10: "codex", 11: "claude"}, required=("code",))
        self.assertTrue(ok, lines)
        ok, lines = self.gate([approve, self.post(11, "code", "REWORK", at="02")], {10: "codex"}, required=("code",))
        self.assertFalse(ok, lines)
        self.assertTrue(any(line.startswith("BLOCK code review: latest verdict is REWORK") for line in lines), lines)

    def test_an_unrecorded_docs_approve_retires_nothing_before_code_may_serve_docs(self):
        # Code review B1 of PR 552, round 5: eligibility applies inside the history walk, so a docs APPROVE no dispatch
        # recorded leaves the eligible docs REWORK open, code markers do not join docs, and the REWORK decides.
        comments = [self.post(10, "docs", "REWORK", at="01"), self.post(11, "code", "APPROVE", at="02"),
                    self.post(12, "docs", "APPROVE", at="03", rulings=(ruling(10),))]
        ok, lines = self.gate(comments, {10: "codex", 11: "codex"})
        self.assertFalse(ok, lines)
        self.assertTrue(any(line.startswith("BLOCK docs review: latest verdict is REWORK") for line in lines), lines)
        # Once its own dispatch records the docs APPROVE, it retires the finding and passes.
        self.assertTrue(self.gate(comments, {10: "codex", 11: "codex", 12: "codex"})[0])

    def test_an_author_family_docs_rework_opens_nothing_that_excludes_an_eligible_code_rework(self):
        # Security review B1 of PR 552, round 5: an author-family docs REWORK opens no docs finding, so the eligible code
        # REWORK still serves docs and blocks the older docs APPROVE.
        comments = [self.post(10, "docs", "APPROVE", at="01"), self.post(11, "code", "REWORK", at="02"),
                    self.post(12, "docs", "REWORK", at="03", reviewer="claude")]
        ok, lines = self.gate(comments, {10: "codex", 11: "codex", 12: "claude"})
        self.assertFalse(ok, lines)
        self.assertTrue(any(line.startswith("BLOCK docs review: latest verdict is REWORK") for line in lines), lines)
        self.assertEqual([r["cid"] for r in sys.modules[mc.candidates.__module__].kind_history(
            comments, lambda who: who in WRITERS, "docs", eligible=lambda r, kind, head: r["cid"] != 12)[0]
            if r.get("refused")], [12])


if __name__ == "__main__":
    unittest.main()
