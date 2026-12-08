"""Tests for skills/review-gate/scripts/merge_check.py: verdicts, checks, owner approval and the CLI."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.merge_check_fixture import (
    BASE, HEAD, OLD, SCRIPT, WRITERS, comment, kinds_of, marker, mc, no_read, pr, review, reviewed, run, run_cli)


class MergeCheckTest(unittest.TestCase):
    def assertBlocked(self, data, reason):
        ok, lines = run(data)
        self.assertFalse(ok, lines)
        self.assertTrue(any(line.startswith("BLOCK") and reason in line for line in lines), lines)

    def test_two_approvals_on_the_head_pass(self):
        ok, lines = run(pr())
        self.assertTrue(ok, lines)

    def test_a_verdict_for_an_older_head_is_stale(self):
        data = pr(comments=[comment(marker("code", "APPROVE", OLD)), comment(marker("security", "APPROVE"))])
        self.assertBlocked(data, "code review: no counted verdict")

    def test_a_later_rework_blocks(self):
        data = pr()
        data["comments"].append(comment(marker("security", "REWORK"), at="2026-11-02T03:00:00Z"))
        self.assertBlocked(data, "security review: latest verdict is REWORK")

    def test_a_newer_approve_replaces_a_rework(self):
        data = pr(comments=[comment(marker("code", "APPROVE")),
                            comment(marker("security", "REWORK"), at="2026-11-02T01:00:00Z"),
                            comment(marker("security", "APPROVE"), at="2026-11-02T04:00:00Z")])
        self.assertTrue(run(data)[0])

    def test_an_edited_verdict_does_not_count(self):
        data = pr(comments=[comment(marker("code", "APPROVE"), edited=True), comment(marker("security", "APPROVE"))])
        self.assertBlocked(data, "code review: no counted verdict")

    def test_a_marker_without_the_edit_flag_does_not_count(self):
        data = pr()
        del data["comments"][0]["includesCreatedEdit"]
        self.assertBlocked(data, "code review: no counted verdict")

    def test_a_quoted_marker_is_not_a_verdict(self):
        data = pr(comments=[comment("> " + marker("code", "APPROVE")),
                            comment("see\n" + marker("code", "APPROVE")),
                            comment(marker("security", "APPROVE"))])
        self.assertBlocked(data, "code review: no counted verdict")

    def test_a_marker_from_an_author_without_write_access_does_not_count(self):
        data = pr(comments=[comment(marker("code", "APPROVE"), who="stranger"),
                            comment(marker("security", "APPROVE"))])
        self.assertBlocked(data, "code review: no counted verdict")

    def test_an_outside_author_needs_an_owner_approval_on_the_head(self):
        self.assertBlocked(pr(author="stranger"), "no owner approved this head")
        self.assertTrue(run(pr(author="stranger", reviews=[review("APPROVED")]))[0])

    def test_an_owner_approval_of_an_older_commit_does_not_count(self):
        self.assertBlocked(pr(author="stranger", reviews=[review("APPROVED", oid=OLD)]),
                           "no owner approved this head")

    def test_a_comment_review_after_an_approval_keeps_the_approval(self):
        reviews = [review("APPROVED"), review("COMMENTED", at="2026-11-02T05:00:00Z")]
        self.assertTrue(run(pr(author="stranger", reviews=reviews))[0])

    def test_a_dismissed_approval_blocks(self):
        reviews = [review("APPROVED"), review("DISMISSED", at="2026-11-02T05:00:00Z")]
        self.assertBlocked(pr(author="stranger", reviews=reviews), "no owner approved this head")

    def test_changes_requested_by_another_owner_blocks(self):
        reviews = [review("APPROVED"), review("CHANGES_REQUESTED", who="bot-reviewer")]
        self.assertBlocked(pr(author="stranger", reviews=reviews), "no owner approved this head")

    def test_the_authors_own_approval_does_not_count(self):
        data = pr(author="stranger", reviews=[review("APPROVED", who="stranger")])
        self.assertBlocked(data, "no owner approved this head")

    def test_failing_or_pending_checks_block(self):
        self.assertBlocked(pr(checks=[{"name": "validate", "conclusion": "FAILURE"}]), "validate=FAILURE")
        self.assertBlocked(pr(checks=[{"name": "validate", "conclusion": "", "status": "IN_PROGRESS"}]),
                           "validate=IN_PROGRESS")

    def test_a_branch_behind_its_base_blocks(self):
        self.assertBlocked(pr(merge_state="BEHIND"), "merge state: BEHIND")

    def test_a_closed_pull_request_is_unknown(self):
        data = pr()
        data["state"] = "MERGED"
        with self.assertRaises(mc.Unknown):
            run(data)

    def test_on_a_tie_the_rework_wins(self):
        data = pr(comments=[comment(marker("code", "APPROVE")),
                            comment(marker("security", "APPROVE"), at="2026-11-02T01:00:00Z"),
                            comment(marker("security", "REWORK"), at="2026-11-02T01:00:00Z")])
        self.assertBlocked(data, "security review: latest verdict is REWORK")

    def test_a_failed_permission_lookup_is_unknown(self):
        def can_write(who):
            raise mc.Unknown("lookup failed")
        with self.assertRaises(mc.Unknown):
            mc.evaluate(pr(), can_write, adopted=False)

    def test_an_uncomputed_merge_state_is_unknown(self):
        for state in ("UNKNOWN", None):
            with self.assertRaises(mc.Unknown):
                run(pr(merge_state=state))

    def test_no_reported_checks_block(self):
        self.assertBlocked(pr(checks=[]), "checks: none reported")

    def test_a_status_context_counts_by_its_state(self):
        self.assertTrue(run(pr(checks=[{"context": "ci/legacy", "state": "SUCCESS"}]))[0])
        self.assertBlocked(pr(checks=[{"context": "ci/legacy", "state": "PENDING"}]), "ci/legacy=PENDING")

    def test_a_full_page_of_comments_is_unknown(self):
        data = pr()
        data["comments"] += [comment("note")] * mc.PAGE
        with self.assertRaises(mc.Unknown):
            run(data)

    def test_a_lane_verdict_counts_only_toward_a_docs_floor(self):
        """The low-risk lane folded into the docs kind (docs/specs/review-kinds.md 6)."""
        data = pr(comments=[comment(marker("code", "APPROVE")),
                            comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))])
        self.assertTrue(mc.evaluate(data, lambda who: who in WRITERS, adopted=False, required={"docs"})[0])
        # A lane_ok callback is read no more.
        ok, lines = mc.evaluate(data, lambda who: who in WRITERS, lambda: (True, []), adopted=False)
        self.assertFalse(ok)
        self.assertTrue(any("took the low-risk lane" in line for line in lines), lines)

    def test_only_a_catalog_pin_is_docs(self):
        # A catalog pin may change only an existing entry's source ref, to a vX.Y.Z tag, and its description.
        base = json.dumps({"name": "cat", "plugins": [
            {"name": "demo", "source": {"source": "github", "repo": "org/demo", "ref": "v0.1.2"},
             "description": "Old text."},
            {"name": "other", "source": {"source": "url", "url": "https://example.com/other.git"}}]})
        def pinned(**change):
            data = json.loads(base)
            entry = data["plugins"][0]
            for key, value in change.items():
                if key == "ref":
                    entry["source"]["ref"] = value
                elif key == "repo":
                    entry["source"]["repo"] = value
                elif key == "drop":
                    data["plugins"].pop()
                elif key == "name":
                    data["name"] = value
                else:
                    entry[key] = value
            return json.dumps(data)
        def check(head, path=".claude-plugin/marketplace.json"):
            texts = {"base": base, "head": head}
            return kinds_of([{"filename": path, "status": "modified"},
                                      {"filename": "README.md", "status": "modified"}],
                                     lambda name, side: texts[side])[0] == {"docs"}
        self.assertTrue(check(pinned(ref="v0.1.3")))
        self.assertTrue(check(pinned(ref="v0.1.3", description="New text.")))
        self.assertTrue(check(pinned(ref="v0.1.3"), ".agents/plugins/marketplace.json"))
        for bad in (pinned(ref="main"), pinned(ref="v0.1.3-rc.1"), pinned(ref=1), pinned(repo="evil/demo"),
                    pinned(drop=True), pinned(name="other"), pinned(homepage="https://example.com"),
                    pinned(description=["x"]), "not json"):
            self.assertFalse(check(bad), bad)
        self.assertFalse(check(pinned(ref="v0.1.3"), "catalog/marketplace.json"))
        # JSON types count: true is not 1, so a changed type stays out.
        strict = json.loads(base); strict["plugins"][0]["strict"] = True
        loose = json.loads(json.dumps(strict)); loose["plugins"][0]["strict"] = 1
        texts = {"base": json.dumps(strict), "head": json.dumps(loose)}
        self.assertEqual(kinds_of([{"filename": ".claude-plugin/marketplace.json", "status": "modified"}],
                                           lambda name, side: texts[side])[0], {"code", "security"})
        # An unchanged ref that is not a tag does not block another entry's pin.
        branch = json.loads(base); branch["plugins"][1]["source"]["ref"] = "main"
        moved = json.loads(json.dumps(branch)); moved["plugins"][0]["source"]["ref"] = "v0.1.3"
        texts = {"base": json.dumps(branch), "head": json.dumps(moved)}
        self.assertEqual(kinds_of([{"filename": ".claude-plugin/marketplace.json", "status": "modified"}],
                                           lambda name, side: texts[side])[0], {"docs"})

    def test_a_manifest_bump_keeps_json_types(self):
        base = '{"name": "demo", "version": "0.1.2", "strict": true}'
        texts = {"base": base, "head": base.replace("0.1.2", "0.1.3").replace("true", "1")}
        self.assertFalse(mc.version_only(texts["base"], texts["head"]))

    def test_former_lane_files_and_their_look_alikes(self):
        base = '{"name": "demo", "version": "0.1.2", "author": {"name": "x"}}'
        texts = {"base": base, "head": base.replace("0.1.2", "0.1.3-dev")}
        read = lambda path, side: texts[side]
        ok = [{"filename": "CHANGELOG.md", "status": "modified"},
              {"filename": ".claude-plugin/plugin.json", "status": "modified"}]
        self.assertEqual(kinds_of(ok, read)[0], {"docs"})
        for bad in (
            {"filename": "CLAUDE.md", "status": "modified"},
            {"filename": "skills/x/SKILL.md", "status": "modified"},
            {"filename": "README.md", "status": "renamed", "previous_filename": "skills/x/SKILL.md"},
            {"filename": "CHANGELOG.md", "status": "renamed", "previous_filename": "skills/x/SKILL.md"},
            {"filename": "CHANGELOG.md", "status": "changed"},
        ):
            self.assertEqual(kinds_of(ok + [bad], read)[0], {"code", "security"}, bad)
        # A release record and the spec index are Markdown: docs whatever they change.
        records = [{"filename": "docs/specs/release-0.3.0.md", "status": "modified"},
                   {"filename": "docs/specs/index.md", "status": "modified"}]
        self.assertEqual(kinds_of(records, no_read)[0], {"docs"})

    def test_a_manifest_qualifies_only_for_its_top_level_version(self):
        base = '{"name": "demo", "version": "0.1.2", "author": {"name": "x"}}'
        self.assertTrue(mc.version_only(base, base.replace("0.1.2", "0.1.3")))
        for head in (
            base.replace('"name": "x"', '"name": "x", "version": "9"'),   # nested version added
            base.replace('"name": "demo"', '"name": "demo", "hooks": "./h.json"'),
            base.replace('"version": "0.1.2", ', ''),                       # version removed
            base.replace('"version": "0.1.2"', '"version": "0.1.2", "version": "0.1.3"'),  # duplicate key
            "not json",
        ):
            self.assertFalse(mc.version_only(base, head), head)

    def test_cli_reads_gh_and_exits_by_result(self):
        result = self.cli(pr())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("MERGE OK", result.stdout)
        self.assertIn("repo acme/demo", result.stdout)

    def test_preflight_keeps_blockers_and_never_records_a_gate_or_receipt(self):
        for code, independent, verdict, summary in (
            (0, False, (True, ["ok    checks"]), "PREFLIGHT OK"),
            (0, True, (True, ["ok    checks"]), "PREFLIGHT OK"),
            (1, True, (False, ["BLOCK independent reviews: author family unknown"]), "MERGE BLOCKED"),
            (2, True, mc.Unknown("checks unavailable"), "UNKNOWN checks unavailable"),
        ):
            out = io.StringIO()
            with self.subTest(code=code, independent=independent), \
                 patch.object(mc, "read_pull_request", return_value=dict(pr(), baseRefOid=BASE)), \
                 patch.object(mc, "writer_check", return_value=lambda who: True), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "compare", side_effect=mc.Unknown("unavailable")), \
                 patch.object(mc, "independent_families"), \
                 patch.object(mc, "host_text", return_value=""), \
                 patch.object(mc, "evaluate", side_effect=verdict if code == 2 else None) as evaluate, \
                 patch.object(mc, "record_gate") as record, \
                 patch.object(mc, "away_receipt") as receipt, patch("sys.stdout", out):
                evaluate.return_value = verdict
                flags = ["--independent"] if independent else []
                self.assertEqual(mc.main(["7", "--repo", "owner/demo", "--preflight", *flags]), code)
                self.assertEqual(evaluate.call_args.kwargs["independent"], independent)
                self.assertIn(summary, out.getvalue())
                self.assertNotIn("MERGE OK", out.getvalue())
                if code == 1:
                    self.assertIn(verdict[1][0], out.getvalue())
                record.assert_not_called()
                receipt.assert_not_called()

    def test_preflight_rejects_other_modes_before_reading_a_pull_request(self):
        for flags in (["--lane"], ["--kinds"], ["--ci-context", "merge-check"],
                      ["--auto-merge"], ["--independent", "--fallback-family", "codex"]):
            with self.subTest(flags=flags), patch.object(mc, "read_pull_request") as read, \
                 patch("sys.stdout", io.StringIO()) as out:
                self.assertEqual(mc.main(["7", "--repo", "owner/demo", "--preflight", *flags]), 2)
                self.assertIn("UNKNOWN --preflight", out.getvalue())
                read.assert_not_called()

    def test_cli_reports_checkpoint_only_for_a_blocked_merge_at_the_limit(self):
        from tests.data_root_fixture import account
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        account(self, Path(folder.name) / "account")
        first = comment(marker("code", "REWORK", OLD))
        second = comment(marker("docs", "REWORK", "c" * 40))
        ineligible = comment(marker("code", "REWORK", "e" * 40), who="visitor")
        for comments, code, checkpoint in (
            ([first, ineligible], 1, False),
            ([first, second], 1, True),
            ([first, second, *reviewed("codex")], 0, False),
        ):
            data = dict(pr(comments=comments), baseRefOid=BASE)
            out = io.StringIO()
            with self.subTest(code=code, checkpoint=checkpoint), \
                 patch.object(mc, "gh", return_value=json.dumps(data)), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "compare", side_effect=mc.Unknown("unavailable")), \
                 patch.object(mc, "permission", side_effect=lambda repo, who: who in WRITERS), \
                 patch.object(mc, "record_gate"), patch("sys.stdout", out):
                self.assertEqual(mc.main(["7", "--repo", "owner/demo"]), code)
                self.assertEqual("checkpoint due: 2/2" in out.getvalue().splitlines(), checkpoint)

    def cli(self, data, *extra, **kwargs):
        """Run the CLI with fake gh contents, without a local clone."""
        return run_cli(data, *extra, **kwargs)

    def test_cli_lane_check(self):
        result = self.cli(pr(), "--lane", files="CHANGELOG.md,.claude-plugin/plugin.json")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"head {HEAD}", result.stdout)
        result = self.cli(pr(), "--lane", files="CHANGELOG.md,CLAUDE.md")
        self.assertEqual(result.returncode, 1, result.stdout)

    def test_cli_permission_404_means_no_access_and_other_errors_are_unknown(self):
        stranger = pr(comments=[comment(marker("code", "APPROVE"), who="stranger"),
                                comment(marker("security", "APPROVE"))])
        self.assertEqual(self.cli(stranger).returncode, 1)
        broken = pr(comments=[comment(marker("code", "APPROVE"), who="broken"),
                              comment(marker("security", "APPROVE"))])
        result = self.cli(broken)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("permission lookup for broken failed", result.stdout)

    def test_compare_fails_closed(self):
        def fake(payload):
            mc.gh = lambda *args: json.dumps(payload)
        real = mc.gh
        try:
            for payload in ({"merge_base_commit": {"sha": "c" * 40}},
                            {"merge_base_commit": {"sha": "c" * 40},
                             "files": [{"filename": f"f{i}", "status": "modified"} for i in range(mc.COMPARE_CAP)]}):
                fake(payload)
                with self.assertRaises(mc.Unknown):
                    mc.compare("acme/demo", "b" * 40, HEAD)
            for payload in ({"files": []}, {"merge_base_commit": None, "files": []},
                            {"merge_base_commit": {"sha": "main"}, "files": []},
                            {"merge_base_commit": {"sha": "c" * 40}, "files": {}}):
                fake(payload)
                with self.assertRaises(mc.Unknown):
                    mc.compare("acme/demo", "b" * 40, HEAD)
            below = [{"filename": f"f{i}", "status": "modified"} for i in range(mc.COMPARE_CAP - 1)]
            fake({"merge_base_commit": {"sha": "c" * 40}, "files": below})
            self.assertEqual(mc.compare("acme/demo", "b" * 40, HEAD), (below, "c" * 40))
        finally:
            mc.gh = real

    def test_cli_requires_the_repository(self):
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "7"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "main", "--repo", "acme/demo"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
