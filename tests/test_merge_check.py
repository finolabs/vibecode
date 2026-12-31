"""Tests for skills/review-gate/scripts/merge_check.py: verdicts, checks, owner approval and the CLI."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.merge_check_fixture import (
    BASE, HEAD, OLD, SCRIPT, WRITERS, VersionRepository, comment, fam, kinds_of, marker, mc, no_read, pr, report,
    review, reviewed, ruling, run, run_cli)


class TiedCommitParsingTest(unittest.TestCase):
    def test_control_bytes_in_message_keep_commit_and_trailer_together(self):
        import review_route

        repo = VersionRepository(self)
        base = repo.git("rev-parse", "HEAD")
        repo.git("commit", "--allow-empty", "-m", "Subject\x1e with a field\x1f separator",
                 "-m", "Co-Authored-By: Codex (gpt-6.2-sol) <noreply@example.com>")
        head = repo.git("rev-parse", "HEAD")

        def git(_, argv, codes):
            self.assertEqual(codes, (0,))
            return 0, repo.git(*argv)

        with patch.multiple(mc, route_git=git, ledger_project=lambda: "demo"), \
                patch.object(review_route, "ledger_records", return_value=[]):
            note = mc.tied_commits({"baseRefOid": base, "headRefOid": head}, review_route, None)
        self.assertIn("1 agent commits have neither a dispatch nor a keep: " + head[:12], note)


class CappedCompareTest(unittest.TestCase):
    def setUp(self):
        self.files = [{"filename": f"file{i}.py", "status": "added"} for i in range(301)]

    def test_local_objects_supply_the_complete_diff_with_modes(self):
        repo = VersionRepository(self, {"old.tsx": "export default 1;\n"})
        base = repo.base
        repo.git("mv", "old.tsx", "view.tsx")
        head = repo.commit({entry["filename"]: "line\n" for entry in self.files[:-1]})
        data = {"files": self.files[:300], "merge_base_commit": {"sha": base}}
        with patch.object(Path, "cwd", return_value=repo.root), patch.object(mc, "gh") as gh:
            gh.return_value = json.dumps(data)
            files, merge_base = mc.compare(repo.slug, base, head, "2")
            gh.assert_called_once_with("api", f"repos/{repo.slug}/compare/{base}...{head}")
        self.assertEqual((len(files), merge_base), (301, base))
        renamed = next(entry for entry in files if entry["filename"] == "view.tsx")
        blob = repo.git("rev-parse", f"{head}:view.tsx")
        self.assertEqual(renamed, {"filename": "view.tsx", "previous_filename": "old.tsx", "status": "renamed",
                                   "base": ("100644", blob), "head": ("100644", blob)})

    def read_hosted(self, pages, *, final_head=HEAD, final_base=BASE, final_count=301):
        repo, number = "acme/demo", "7"
        data = {"files": self.files[:300], "merge_base_commit": {"sha": OLD}}
        pull = {"changed_files": 301, "base": {"sha": BASE}, "head": {"sha": HEAD}}
        final = {"changed_files": final_count, "base": {"sha": final_base}, "head": {"sha": final_head}}
        endpoint = f"repos/{repo}/pulls/{number}"
        with patch.object(mc, "gh", side_effect=map(json.dumps, (data, pull, pages, final))) as gh:
            try:
                return mc.compare(repo, BASE, HEAD, number)
            finally:
                self.assertIn((("api", f"{endpoint}/files?per_page=100", "--paginate", "--slurp"), {}), gh.call_args_list)

    def test_paginated_files_supply_all_301_when_objects_are_missing(self):
        pages = [self.files[i:i + 100] for i in range(0, 301, 100)]
        self.assertEqual(self.read_hosted(pages), (self.files, OLD))

    def test_incomplete_or_moved_pull_request_is_refused(self):
        pages = [self.files[i:i + 100] for i in range(0, 301, 100)]
        for listed, moved in ((pages[:-1], {}), (pages[:-1] + [pages[0][:1]], {}),
                              (pages, {"final_head": OLD}), (pages, {"final_base": OLD}),
                              (pages, {"final_count": 300})):
            with self.subTest(moved=moved, lengths=[len(page) for page in listed]), self.assertRaises(mc.Unknown):
                self.read_hosted(listed, **moved)


class VersionFlowTest(unittest.TestCase):
    def setUp(self):
        self.repo = VersionRepository(self)
        self.enterContext(patch.object(Path, "cwd", return_value=self.repo.root))
        self.enterContext(patch.multiple(mc, gh=self.repo.gh, permission=lambda *_: True,
                                        adoption_at=lambda *_: (False, False), ledger_walk=lambda *_: None,
                                        deferred_receipt=lambda *_: None, route_evidence_note=lambda *_: None,
                                        record_gate=lambda *_: None, away_receipt=lambda *_: False,
                                        auto_merge_setting=lambda *_: ("off", "user")))

    def gate(self, number, *options):
        out = io.StringIO()
        with redirect_stdout(out):
            result = mc.main([str(number), "--repo", self.repo.slug, "--full", *options])
        return result, out.getvalue()

    def assert_gate(self, status, phrase, number=1, options=()):
        result, text = self.gate(number, *options)
        self.assertEqual(result, status, text)
        self.assertIn(phrase, text)
        if phrase == "LIGHT UNIT MERGE OK":
            self.assertNotIn("note  auto-merge:", text)

    def light_settings(self):
        import project_store
        self.repo.settings()
        project_store.write_setting(self.repo.root, "unit-review", "light")
        self.repo.commit({"AGENTS.md": "# Repository instructions\n"})

    def test_large_sensitive_change_merges_as_tiny_until_raised_in_the_body(self):
        self.light_settings()
        self.repo.commit({"AGENTS.md": "Sensitive unit path: auth/*\n"})
        unit = self.repo.unit(2, {"auth/login.py": "line\n" * 2000})
        unit["comments"] = []
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]

        self.assert_gate(0, "Tiny light unit", 2, ("--kinds",))
        with patch.object(mc, "local_receipt", side_effect=AssertionError("no test receipt needed")), \
                patch.object(mc, "auto_merge_setting", return_value=("on", "project")) as effective:
            self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)
            effective.assert_not_called()

        unit["body"] = "Unit review level: Small"
        self.assert_gate(0, "Tiny light unit", 2, ("--kinds",))
        unit["body"] = "Description\r\nUnit review level: Large\r\n"
        self.assert_gate(0, "Large light unit", 2, ("--kinds",))
        self.assert_gate(1, "BLOCK code review", 2)
        unit["comments"] = [comment(report("code", "APPROVE", unit["headRefOid"]))]
        with patch.object(mc, "independent_families", return_value=fam("claude", posted=("codex",))):
            self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)

    def test_base_test_policy_on_request_keeps_full_unit_behavior(self):
        self.light_settings()
        self.repo.commit({"AGENTS.md": "Test policy: on request\n"})
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        with patch.object(mc, "compare", return_value=([{"filename": "code.py", "status": "modified"}],
                                                        unit["baseRefOid"])):
            status, out = self.gate(2)
            self.assertEqual(status, 0, out)
            self.assertIn("ok    code review: APPROVE", out)
            self.assertIn("no hosted checks reported", out)
            self.assertNotIn("LIGHT UNIT MERGE OK", out)

    def test_removing_or_replacing_a_root_unit_policy_line_withholds_light_verdict(self):
        self.light_settings()
        for number, (original, proposed) in enumerate((
                ("Unit reviews: light", "Unit reviews: full"), ("Unit review level: Large", "Unit review level: Small"),
                ("Sensitive unit path: services/private/*", ""), ("Test policy: test points", "")), start=2):
            with self.subTest(original=original):
                self.repo.commit({"AGENTS.md": f"{original}\n"})
                unit = self.repo.unit(number, {"AGENTS.md": f"{proposed}\n", "code.py": "unit\n"})
                unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
                with patch.object(mc, "compare", return_value=([{"filename": "AGENTS.md", "status": "modified"}],
                                                                unit["baseRefOid"])):
                    status, out = self.gate(number)
                self.assertEqual(status, 0, out)
                self.assertIn("ok    code review: APPROVE", out)
                self.assertNotIn("LIGHT UNIT MERGE OK", out)

    def test_adding_a_stricter_root_unit_policy_line_can_pass(self):
        self.light_settings()
        policy = "Sensitive unit path: services/private/*\n"
        self.repo.commit({"AGENTS.md": policy})
        unit = self.repo.unit(2, {"AGENTS.md": policy + "Sensitive unit path: services/partner/*\n"})
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)

    def linked_context(self, files, **options):
        """`local_context` of a commit whose root holds `files`; a `Path` value is a link."""
        for name in mc.ADOPTION_FILES:
            (self.repo.root / name).unlink(missing_ok=True)
        for name, body in files.items():
            if isinstance(body, Path):
                (self.repo.root / name).symlink_to(body)
        tree = self.repo.commit({"note.txt": repr((files, options)),
                                 **{name: body for name, body in files.items() if isinstance(body, str)}})
        with mc.release_objects(self.repo.root) as git:
            return {mc.os.fsdecode(name): text for name, text in mc.local_context(git, tree, **options)}

    def test_a_link_to_the_other_instruction_file_reads_its_text(self):
        policy = "Unit reviews: light\n"
        for name, target in (("AGENTS.md", "CLAUDE.md"), ("CLAUDE.md", "AGENTS.md")):
            with self.subTest(name=name):
                files = {name: Path(target), target: policy}
                self.assertEqual(self.linked_context(files), {name: policy, target: policy})
                self.assertEqual(self.linked_context(files, linked=False), {target: policy})

    def test_any_other_instruction_link_is_unknown(self):
        for files in ({"AGENTS.md": Path("docs/CLAUDE.md"), "CLAUDE.md": "x\n"}, {"AGENTS.md": Path("CLAUDE.md")},
                      {"AGENTS.md": Path("NOTES.md"), "CLAUDE.md": "x\n"}, {"AGENTS.md": Path("AGENTS.md"), "CLAUDE.md": "x\n"},
                      {"AGENTS.md": Path("CLAUDE.md"), "CLAUDE.md": Path("AGENTS.md")},
                      {"AGENTS.md": Path("CLAUDE.md"), "CLAUDE.md": "x" * (mc.ADOPTION_CAP + 1)}):
            with self.subTest(files=str(files)[:80]), self.assertRaises(mc.Unknown):
                self.linked_context(files)

    def test_a_linked_instruction_file_keeps_the_light_unit_and_one_diagram_policy(self):
        self.light_settings()
        (self.repo.root / "AGENTS.md").unlink()
        (self.repo.root / "AGENTS.md").symlink_to("CLAUDE.md")
        base = self.repo.commit({"CLAUDE.md": "Diagram sources: static\n"})
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)
        with mc.release_objects(self.repo.root) as git:
            self.assertTrue(mc.diagram_policy_at(base, git=git))

    def test_draft_unit_cannot_get_a_light_merge_verdict(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        unit["isDraft"] = True
        status, out = self.gate(2)
        self.assertEqual(status, 0, out)
        self.assertIn("MERGE OK: merge pinned", out)
        self.assertNotIn("LIGHT UNIT MERGE OK", out)
        unit["isDraft"] = False
        self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)

    def test_light_units_need_head_evidence_and_keep_explicit_reviews(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["comments"] = []
        self.assert_gate(1, "BLOCK checks", 2)
        with patch.object(mc, "local_receipt", return_value=(True, "passed")) as receipt:
            self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)
            receipt.assert_called_with(unit["headRefOid"], self.repo.slug, base=unit["baseRefOid"])
            unit["body"] = "<!-- fnl-router depth=MIN trigger=none add=code -->"
            self.assert_gate(1, "BLOCK code review", 2)
            unit["body"] = ""
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)

    def test_a_light_unit_without_hosted_checks_passes_on_the_writers_receipt_at_its_head(self):
        import review_route

        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["comments"] = []

        def ledger(**change):
            start = dict(event="start", id="w1", ts="2026-11-01T00:00:00Z", agent="codex",
                         kind=change.pop("kind", "implement"))
            finish = dict(dict(event="finish", id="w1", ts="2026-11-02T00:00:00Z", outcome="accepted",
                               verified_head=unit["headRefOid"]), **change)
            return patch.object(review_route, "read_ledger", return_value=json.dumps(start) + "\n" + json.dumps(finish))

        with ledger():
            self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)
            for conclusion in ("FAILURE", None):  # failing, then pending
                unit["statusCheckRollup"] = [{"name": "build", "conclusion": conclusion, "status": "IN_PROGRESS"}]
                self.assert_gate(1, "BLOCK checks", 2)
            unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SKIPPED"}]
            self.assert_gate(1, "BLOCK checks", 2)
            unit["statusCheckRollup"] = []
        for change in (dict(verified_head=unit["baseRefOid"]), dict(outcome="rejected"), dict(kind="review")):
            with self.subTest(change=change), ledger(**change):
                self.assert_gate(1, "BLOCK checks", 2)
        refused = "the writer's verification receipt does not count: "
        with ledger(), patch.object(mc, "release_objects", side_effect=mc.Unknown("unreadable")):
            self.assertEqual(mc.hosted_expected(self.repo.root, unit["baseRefOid"]),
                             "the workflow files of the base commit could not be read")
        with ledger():
            self.repo.settings(hosted=True)
            self.assert_gate(1, refused + "`hosted-ci` is on", 2)
            self.repo.settings()
            import project_store
            project_store.write_setting(self.repo.root, "hosted-ci", "off")
            self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)
        self.repo.commit({".github/workflows/ci.yml": "on: pull_request\n"})
        unit = self.repo.unit(3, {"code.py": "other unit\n"})
        unit["comments"] = []
        with ledger():
            self.assert_gate(1, refused + "the base commit holds files under .github/workflows", 3)

    def test_light_unit_keeps_explicit_kinds_and_reads_empty_context(self):
        self.light_settings()
        self.repo.commit({"AGENTS.md": ""})
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["body"] = "<!-- fnl-router depth=MIN trigger=none add=code,docs,ui -->"
        result, text = self.gate(2, "--kinds")
        self.assertEqual(result, 0, text)
        self.assertIn("Tiny light unit", text)
        self.assertIn("kinds: code docs ui", text)

    def test_plain_light_verdict_needs_recorded_independent_approvals_of_each_kind(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "line\n" * 501})
        unit["body"] = "Unit review level: Large\n<!-- fnl-router depth=MIN trigger=none add=ui -->"
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        unit["comments"].append(comment(report("ui", "APPROVE", unit["headRefOid"], reviewer="antigravity")))

        for families, detail in (
                (fam("antigravity", posted=("codex", "antigravity")), "same family as the pull request author"),
                (fam("claude", posted=("codex",)), "no accepted antigravity review dispatch at this head"),
                (None, "the author families or the posting records cannot be determined")):
            def walk(_item, kind, _head):
                return "pending" if kind == "ui" and families and "antigravity" not in families["posted"] else True

            with self.subTest(detail=detail), patch.object(mc, "independent_families", return_value=families), \
                    patch.object(mc, "ledger_walk", return_value=walk), \
                    patch.object(mc, "auto_merge_setting", return_value=("on", "project")):
                status, out = self.gate(2)
                self.assertEqual(status, 0, out)
                self.assertIn("ok    ui review: APPROVE", out)
                self.assertIn("MERGE OK: merge pinned", out)
                self.assertNotIn("LIGHT UNIT MERGE OK", out)
                self.assertNotIn("note  auto-merge:", out)
                explanation = [line for line in out.splitlines() if "merge needs the owner's go" in line]
                self.assertEqual(len(explanation), 1, out)
                self.assertIn(detail, explanation[0])

        with patch.object(mc, "independent_families", return_value=fam("claude", posted=("codex", "antigravity"))), \
                patch.object(mc, "auto_merge_setting", return_value=("on", "project")):
            self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)
            status, out = self.gate(2, "--independent")
            self.assertEqual(status, 0, out)
            self.assertIn("MERGE OK: merge pinned", out)
            self.assertNotIn("note  auto-merge:", out)

    def test_auto_merge_holds_a_light_unit_with_an_open_finding_as_the_plain_check_does(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        unit["comments"] = [comment(report("ui", "REWORK", unit["baseRefOid"]), cid=101),
                            comment(report("code", "APPROVE", unit["headRefOid"]), at="2026-11-02T02:00:00Z")]
        held = "note  light unit: open review findings (ui). The merge needs the owner's go."
        with patch.object(mc, "independent_families", return_value=fam("claude", posted=("codex",))), \
                patch.object(mc, "auto_merge_setting", return_value=("on", "project")), \
                patch.object(mc, "merge_order_notes", return_value=[]):
            status, out = self.gate(2)
            self.assertEqual(status, 0, out)
            self.assertIn(held, out)
            self.assertNotIn("LIGHT UNIT MERGE OK", out)
            status, out = self.gate(2, "--auto-merge")
            self.assertEqual(status, 1, out)
            self.assertIn(held, out)
            self.assertTrue(out.rstrip().endswith("AUTO-MERGE NO: ask the owner"), out)
            unit["comments"].append(comment(report("ui", "APPROVE", unit["headRefOid"], rulings=[ruling(101)]),
                                            at="2026-11-02T03:00:00Z"))
            self.assert_gate(0, "AUTO-MERGE OK", 2, ("--auto-merge",))

    def test_independent_holds_a_light_unit_with_an_open_finding_and_records_no_away_receipt(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        rework = comment(report("ui", "REWORK", unit["baseRefOid"]), cid=101)
        code = comment(report("code", "APPROVE", unit["headRefOid"]), at="2026-11-02T02:00:00Z")
        ruled = comment(report("ui", "APPROVE", unit["headRefOid"], rulings=[ruling(101)]), at="2026-11-02T03:00:00Z")
        held = "note  light unit: open review findings (ui). The merge needs the owner's go."
        for lease in (False, True):
            for preflight in ((), ("--preflight",)):
                with self.subTest(lease=lease, preflight=preflight), \
                        patch.object(mc, "independent_families", return_value=fam("claude", posted=("codex",))), \
                        patch.object(mc, "record_gate") as record, \
                        patch.object(mc, "away_receipt", return_value=lease) as receipt:
                    unit["comments"] = [rework, code]
                    status, out = self.gate(2, "--independent", *preflight)
                    self.assertEqual(status, 1, out)
                    self.assertIn(held, out)
                    self.assertNotIn("MERGE OK", out)
                    self.assertNotIn("PREFLIGHT OK", out)
                    self.assertTrue(out.rstrip().endswith("MERGE OWNER ONLY: a light unit has open review findings; "
                                                          "the owner merges by hand"), out)
                    receipt.assert_not_called()
                    self.assertEqual(record.call_count, 0 if preflight else 1)

                    unit["comments"] = [rework, code, ruled]
                    status, out = self.gate(2, "--independent", *preflight)
                    self.assertEqual(status, 0, out)
                    self.assertIn("PREFLIGHT OK" if preflight else "MERGE OK: merge pinned", out)
                    self.assertNotIn("light unit: open", out)
                    self.assertEqual(receipt.call_count, 0 if preflight else 1)
                    self.assertEqual("receipt: recorded" in out, lease and not preflight)

    def test_full_units_keep_their_reviews_and_optional_hosted_checks(self):
        import project_store
        self.light_settings()
        for number, context in ((2, None), (3, "Unit reviews: full\n"), (4, None)):
            if number == 2:
                project_store.write_setting(self.repo.root, "unit-review", "full")
            if number == 3:
                project_store.write_setting(self.repo.root, "unit-review", "light")
            if context:
                self.repo.commit({"CLAUDE.md": context})
            if number == 4:
                (self.repo.root / "CLAUDE.md").write_bytes(b"\xff")
                self.repo.git("add", "CLAUDE.md")
                self.repo.git("commit", "-qm", "Unreadable context")
            unit = self.repo.unit(number, {"code.py": "unit\n", **({"CLAUDE.md": "# Changed at head\n"} if context else {})})
            with patch.object(mc, "compare", return_value=([{"filename": "code.py", "status": "modified"}],
                                                            unit["baseRefOid"])):
                result, out = self.gate(number)
                self.assertEqual(result, 0, out)
                self.assertNotIn("LIGHT UNIT", out)
                self.assertIn("no hosted checks reported", out)
                unit["comments"] = []
                self.assert_gate(1, "BLOCK code review", number)

    def test_open_rework_of_any_kind_keeps_a_rewritten_unit_large(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["body"] = "Rewritten description"
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        comments = {
            "ui": comment(report("ui", "REWORK", unit["headRefOid"]), cid=101),
            "security": comment(marker("security", "REWORK", unit["baseRefOid"]), cid=102),
        }
        for kind, blocked in comments.items():
            with self.subTest(kind=kind):
                unit["comments"] = [blocked]
                self.assert_gate(0, f"Large light unit (counted {kind} REWORK)", 2, ("--kinds",))
                status, out = self.gate(2)
                self.assertEqual(status, 1, out)
                self.assertIn("BLOCK code review", out)
                self.assertNotIn("LIGHT UNIT MERGE OK", out)

        unit["comments"] = [comment(report("ui", "REWORK", unit["baseRefOid"]), cid=101),
                            comment(report("ui", "APPROVE", unit["headRefOid"]), at="2026-11-02T01:30:00Z")]
        self.assert_gate(0, "Large light unit (counted ui REWORK)", 2, ("--kinds",))
        unit["comments"].append(comment(report("ui", "APPROVE", unit["headRefOid"], rulings=[ruling(101)]),
                                        at="2026-11-02T02:00:00Z"))
        self.assert_gate(0, "Tiny light unit", 2, ("--kinds",))
        self.assert_gate(0, "LIGHT UNIT MERGE OK", 2)

    def test_edited_and_non_writer_rework_do_not_raise_a_unit(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        body = report("code", "REWORK", unit["headRefOid"])
        unit["comments"] = [comment(body, edited=True), comment(body, who="visitor")]
        with patch.object(mc, "permission", side_effect=lambda repo, who: who in WRITERS):
            self.assert_gate(0, "Tiny light unit", 2, ("--kinds",))

    def test_unreadable_comments_withhold_the_light_unit_level(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        for comments in (None, [{}] * mc.PAGE):
            with self.subTest(unreadable=comments is None):
                unit["comments"] = comments
                with patch.object(mc, "compare", return_value=([{"filename": "code.py", "status": "modified"}],
                                                                unit["baseRefOid"])):
                    status, out = self.gate(2, "--kinds")
                self.assertEqual(status, 0, out)
                self.assertIn("kinds: code", out)
                self.assertNotIn("Tiny light unit", out)

    def test_unreviewed_light_unit_stays_uncovered_in_version(self):
        self.light_settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["comments"] = []
        self.repo.land(unit)
        self.repo.receipt()
        self.repo.release()
        self.assert_gate(1, f"uncovered commit: {unit['headRefOid'][:12]}")
        self.assert_gate(1, "BLOCK code review")

    def test_unit_checks_code_docs_ui_and_hosted_checks_without_receipts(self):
        self.repo.settings()
        self.repo.approved_checks()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        cases = (("code.py", True, "security: at the version"),
                 ("guide.md", False, "BLOCK docs review"), ("widget.tsx", False, "BLOCK ui review"))
        with patch.object(mc, "tree_modes", return_value={"guide.md": "100644"}):
            for file, passing, line in cases:
                with self.subTest(file=file), patch.object(mc, "compare", return_value=(
                        [{"filename": file, "status": "modified"}], self.repo.base)):
                    unit["comments"] = [] if file == "guide.md" else [comment(report("code", "APPROVE", unit["headRefOid"]))]
                    self.assert_gate(0 if passing else 1, line, 2)
        with patch.object(mc, "compare", return_value=([{"filename": "code.py", "status": "modified"}], self.repo.base)):
            unit["statusCheckRollup"] = [{"name": "lint", "conclusion": "FAILURE"}]
            self.assert_gate(1, "lint=FAILURE", 2)
            unit["statusCheckRollup"] = []
            unit["body"] = "<!-- fnl-router depth=MIN trigger=none add=security -->"
            self.assert_gate(1, "BLOCK security review", 2)
            unit["body"] = ""
            unit["comments"] = [comment(report("code", "REWORK", unit["headRefOid"]))]
            self.assert_gate(1, "latest verdict is REWORK", 2)
        with patch.object(mc, "compare", side_effect=mc.Unknown("incomplete comparison")):
            self.assert_gate(2, "unit review needs every changed file listed", 2)

    def test_no_project_setting_keeps_unit_release_and_hotfix_output(self):
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        with patch.object(mc, "compare", return_value=([{"filename": "code.py", "status": "modified"}], self.repo.base)):
            for base, branch in ((self.repo.branch, "unit-2"), ("main", self.repo.branch), ("main", "hotfix/patch")):
                head = unit["headRefOid"]
                unit.update(baseRefName=base, headRefName=branch, comments=[comment(report("code", "APPROVE", head))])
                with self.subTest(branch=branch):
                    result, out = self.gate(2)
                    self.assertEqual(result, 1)
                    self.assertEqual(out, f"repo {self.repo.slug} pull request #2\nhead {head}\n"
                                          "kinds: code security (code: code.py)\n"
                                          "ok    code review: APPROVE (2026-11-02T01:00:00Z)\n"
                                          "BLOCK security review: no counted verdict for this head\n"
                                          "ok    author has write access\nBLOCK checks: none reported\n"
                                          "MERGE BLOCKED\n")
            self.repo.settings()
            self.assertEqual(self.gate(2), (1, out))  # The hotfix stays on the ordinary gate.
            unit.update(headRefName=self.repo.branch, isCrossRepository=True)
            self.assert_gate(1, "BLOCK security review", 2)
            unit.update(headRefName="unit-2", baseRefName=self.repo.branch)
            with patch.object(mc, "checkout_origin", return_value=("another", "repo")):
                self.assert_gate(1, "BLOCK security review", 2)

    def test_unit_skipped_shards_need_a_hosted_success(self):
        self.repo.settings()
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["statusCheckRollup"] = [{"name": "tests", "conclusion": "SKIPPED"}]
        with patch.object(mc, "compare", return_value=([{"filename": "code.py", "status": "modified"}],
                                                         self.repo.base)):
            self.assert_gate(1, "no check succeeded", 2)
            unit["statusCheckRollup"].append({"name": "checks", "conclusion": "SUCCESS"})
            self.assert_gate(0, "MERGE OK", 2)
            unit["statusCheckRollup"][0]["conclusion"] = "CANCELLED"
            self.assert_gate(1, "BLOCK checks", 2)

    def test_user_default_applies_until_the_project_overrides_it(self):
        import project_store
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        files = [{"filename": "code.py", "status": "modified"}]
        with (patch("settings.release_flow", return_value={"release_branch": True}),
              patch.object(mc, "compare", return_value=(files, self.repo.base))):
            self.assert_gate(0, "security: at the version", 2)
            unit["baseRefName"] = "dev/v1.2.3-preview"
            self.assert_gate(1, "BLOCK security review", 2)
            unit["baseRefName"] = self.repo.branch
            with patch.object(project_store, "release_project_settings", return_value=("unreadable", {})):
                self.assert_gate(1, "BLOCK security review", 2)
            project_store.write_setting(self.repo.root, "release-branch", "off")
            self.assert_gate(1, "BLOCK security review", 2)

    def test_large_version_needs_full_tests_and_every_security_part(self):
        self.repo.settings()
        self.repo.land(self.repo.unit(2, {f"large/file-{i}.py": "# reviewed\n" for i in range(150)}))
        unit = self.repo.unit(3, {f"large/file-{i}.py": "# reviewed\n" for i in range(150, 301)})
        head = self.repo.land(unit)
        part = comment(report("security", "APPROVE", head).replace("model=synthetic", "model=synthetic part=1/2"))
        release = self.repo.release([part])
        with patch.object(mc, "compare", side_effect=AssertionError("the host comparison was used")):
            self.assert_gate(1, "no batch receipt at this head")
            self.repo.receipt(unit["headRefOid"])
            self.assert_gate(1, "no batch receipt at this head")
            self.repo.receipt(modules=("tests.test_other",))
            self.assert_gate(1, "does not cover tests.test_sample")
            self.repo.receipt()
            self.assert_gate(1, "missing part 2/2")
            release["comments"].append(comment(part["body"].replace("part=1/2", "part=2/2")))
            self.assert_gate(0, "MERGE OK")

    def test_version_deadline_is_per_merged_unit(self):
        import review_carry

        self.repo.settings()
        self.repo.land(self.repo.unit(2, {"first.py": "first unit\n"}))
        self.repo.land(self.repo.unit(3, {"second.py": "second unit\n"}))
        self.repo.release()
        self.repo.receipt()

        def gh(*args):
            nonlocal elapsed
            if args[:2] == ("pr", "view"):
                elapsed += delays.get(args[2], 0)
            return self.repo.gh(*args)

        for delays, status, phrase in (
                ({"2": 70, "3": 70}, 0, "MERGE OK"),
                ({"2": 121}, 2, "UNKNOWN comparing the local release commits took too long")):
            with self.subTest(delays=delays):
                elapsed = 0
                with (patch.object(mc, "gh", gh),
                      patch.object(review_carry, "time", SimpleNamespace(monotonic=lambda: elapsed))):
                    self.assert_gate(status, phrase)

    def test_uncovered_commit_needs_code_at_release_head(self):
        self.repo.settings()
        self.repo.land(self.repo.unit(2, {"unit.py": "unit\n"}))
        direct = self.repo.commit({"code.py": "version change\n"})
        release = self.repo.release()
        self.repo.receipt()
        self.assert_gate(1, f"uncovered commit: {direct[:12]}")
        release["comments"].append(comment(report("code", "APPROVE", self.repo.base)))
        self.assert_gate(1, "BLOCK code review")
        release["comments"].append(comment(report("code", "APPROVE", direct)))
        self.assert_gate(0, "MERGE OK")

    def test_counted_version_review_leaves_only_the_fix_to_review(self):
        import review_route

        self.repo.settings(hosted=True)

        def change(path):
            self.repo.commit({path: "synthetic change\n"})
            self.repo.git("commit", "--amend", "-qm",
                          "Synthetic change\n\nCo-Authored-By: Claude <noreply@example.com>")
            return self.repo.git("rev-parse", "HEAD")

        first = change("first.py")
        earlier = change("second.py")
        fix = change("fix.py")
        head = change("fix_tests.py")
        parts = [comment(report("code", "APPROVE", earlier).replace("model=synthetic", f"part={i}/2"), cid=100 + i)
                 for i in (1, 2)]
        security = comment(report("security", "APPROVE", head).replace(" model=synthetic", ""), cid=103)
        delta = comment(report("code", "APPROVE", head).replace(" model=synthetic", ""),
                        at="2026-11-03T01:00:00Z", cid=104)
        rework = comment(report("code", "REWORK", head).replace(" model=synthetic", ""),
                         at="2026-11-03T02:00:00Z", cid=105)
        release = self.repo.release([*parts, security], checks=[{"name": "suite", "conclusion": "SUCCESS"}])
        rows = [dict(event="bind", head=oid, agent="claude", ts="2026-11-01T00:00:00Z")
                for oid in (earlier, head)]
        for item in (*parts, security, delta, rework):
            cid = mc.comment_id(item)
            kind, oid = mc.comment_marker(item).group(1, 2)
            rows.extend([dict(event="start", id=f"r{cid}", ts="2026-11-01T00:00:00Z", kind="review",
                              agent="codex", model="", review_kinds=[kind]),
                         dict(event="finish", id=f"r{cid}", ts="2026-11-03T03:00:00Z", outcome="accepted",
                              reviewed_head=oid, review_posted=True, review_comments=[cid])])
        ledger = "\n".join(map(json.dumps, rows))
        no_review_ledger = "\n".join(map(json.dumps, rows[:2]))

        def uncovered(data, evidence):
            with (patch.object(review_route, "read_ledger", return_value=evidence),
                  patch.object(review_route, "local_ledger", return_value=evidence),
                  mc.release_objects(self.repo.root) as git):
                gaps, _ = mc.version_coverage(git, self.repo.root, self.repo.slug, data, lambda _: True,
                                              independent=True)
            return set(gaps)

        with self.subTest("two new commits"):
            self.assertEqual(uncovered(release, ledger), {fix, head})
        with self.subTest("split code review narrows the fix brief"):
            view = review_route.kind_round(release["comments"], lambda _: True, "code", head, self.repo.base,
                                           self.repo.root, ledger, fetch=False, version=True)
            self.assertEqual((view["scope"], view["baseline"]), ("narrowed", earlier))
        with self.subTest("missing posting record"):
            self.assertEqual(uncovered(release, no_review_ledger), {first, earlier, fix, head})
        with self.subTest("same family"):
            same_family = [dict(item, body=item["body"].replace("Reviewer: codex", "Reviewer: claude"))
                           for item in parts]
            self.assertEqual(uncovered(dict(release, comments=same_family),
                                       ledger.replace('"agent": "codex"', '"agent": "claude"')),
                             {first, earlier, fix, head})
        with self.subTest("later REWORK"):
            self.assertEqual(uncovered(dict(release, comments=[*parts, security, rework]), ledger),
                             {first, earlier, fix, head})
        with self.subTest("reviewed head no longer an ancestor"):
            self.repo.git("switch", "-qc", "other-release", self.repo.base)
            other = change("other.py")
            self.assertEqual(uncovered(dict(release, headRefOid=other), ledger), {other})
        with self.subTest("delta review finishes coverage"):
            release["comments"].append(delta)
            with (patch.object(review_route, "read_ledger", return_value=ledger),
                  patch.object(review_route, "local_ledger", return_value=ledger)):
                self.assert_gate(0, "MERGE OK", options=("--independent",))
        with self.subTest("base moved"):
            self.repo.git("switch", "-q", "main")
            moved = change("main.py")
            self.repo.git("switch", "-q", self.repo.branch)
            self.repo.git("merge", "-q", "--no-edit", "main")
            synced = change("sync.py")
            updated = dict(release, headRefOid=synced, baseRefOid=moved, comments=parts)
            self.assertTrue({first, earlier, fix, head, synced} <= uncovered(updated, ledger))

    def test_version_kinds_match_in_gate_router_and_brief(self):
        import release_stage
        import review_brief
        import review_route

        self.repo.settings(hosted=True)
        added = "<!-- fnl-router depth=NORMAL trigger=none add=docs,ui -->"
        for filename, body, landed, expected in (
                ("feature.py", added, True, {"security", "docs", "ui"}),
                ("docs/diagrams/release.html", "", True, {"security", "ui"}),
                ("fix.py", added, False, {"code", "security", "docs", "ui"})):
            if landed:
                unit = self.repo.unit(len(self.repo.pulls) + 2, {filename: "synthetic\n"})
                if filename.endswith(".html"):
                    unit["comments"].append(comment(report("ui", "APPROVE", unit["headRefOid"])))
                self.repo.land(unit)
            else:
                self.repo.commit({filename: "synthetic\n"})
            data = self.repo.release([], checks=[{"name": "suite", "conclusion": "SUCCESS"}])
            data["body"] = body
            head = data["headRefOid"]

            def route_rows(*args, kinds, **kwargs):
                return [("claude", "synthetic", kind) for kind in kinds]

            for flags in ((), ("--kinds",), ("--ci-context", "synthetic-gate")):
                with self.subTest(filename=filename, surface=flags or "merge"):
                    _, output = self.gate(1, *flags)
                    line = next(line for line in output.splitlines() if line.startswith("kinds: "))
                    self.assertEqual(set(line.split(" (", 1)[0].split()[1:]), expected, output)
            with (self.subTest(filename=filename, surface="router"), redirect_stdout(io.StringIO()) as out,
                  patch("sys.stderr", io.StringIO()) as err):
                with (patch.multiple(review_route, version_gate=lambda: mc, routing_host_text=lambda: "",
                                     held_lines=lambda *_: ([], set()), head_exceptions=lambda *_: {},
                                     author_evidence=lambda *_, **_kw: (("codex",), {}), route=route_rows,
                                     at_pull_request_head=lambda *_: True),
                      patch.object(review_route.review_pr, "gh", self.repo.gh),
                      patch.object(review_route.dm, "live_quota", return_value=([], {}))):
                    code = review_route.main(["--pr", "1", "--repo", self.repo.slug, "--base", self.repo.base])
                self.assertEqual(code, 0, out.getvalue())
                self.assertEqual({line.split()[-1] for line in out.getvalue().splitlines()}, expected)
                self.assertEqual(err.getvalue(), "" if landed else f"uncovered commit: {head[:12]}\n")
            with self.subTest(filename=filename, surface="brief"), redirect_stdout(io.StringIO()) as out:
                with (patch.object(review_brief, "mc", mc),
                      patch.object(release_stage, "gate", mc),
                      patch.object(mc, "independent_families", return_value=fam("claude"))):
                    code = review_brief.main(["1", "--repo", self.repo.slug, "--head", head,
                                              "--kind", "code,security,docs,ui"])
                self.assertEqual(code, 0, out.getvalue())
                need = out.getvalue().split("## Need\n")[1].split("\n\n")[0]
                self.assertEqual({line.split(":")[0].removeprefix("- ") for line in need.splitlines()
                                  if ": needed:" in line}, expected)

    def test_fix_round_needs_every_part_every_open_id_and_the_same_base(self):
        import review_route

        self.repo.settings()
        _, parts, approval, ledger = self.repo.security_fix()
        release = self.repo.release([*parts, approval])
        with (patch.object(review_route, "local_ledger", return_value=ledger),
              patch.object(review_route, "author_evidence", return_value=(("claude",), {}))):
            self.assert_gate(0, "MERGE OK")
            only_first = dict(approval, body=approval["body"].replace(ruling(102) + "\n", ""))
            release["comments"] = [*parts, only_first]
            self.assert_gate(1, "BLOCK security review")
            release["comments"] = [parts[0], only_first]
            self.assert_gate(1, "no-baseline")
            release["comments"] = [*parts, approval]
            with patch.object(review_route, "author_evidence", return_value=(("codex",), {})):
                self.assert_gate(1, "no-baseline")
            self.repo.git("switch", "-q", "main")
            tip = self.repo.commit({"base.py": "changed base\n"})
            self.repo.git("switch", "-q", self.repo.branch)
            self.repo.git("merge", "-q", "--no-edit", "main")
            new_head = self.repo.git("rev-parse", "HEAD")
            release.update(baseRefOid=tip, headRefOid=new_head)
            release["comments"] = [*parts, dict(approval, body=approval["body"].replace(
                mc.comment_marker(approval)[2], new_head)), comment(report("code", "APPROVE", new_head))]
            self.repo.receipt()
            self.assert_gate(1, "base-moved")

    def assert_security_chain(self, status, phrase, **chain):
        import review_route

        self.repo.settings()
        ledger = self.repo.security_chain(**chain)
        with (patch.object(review_route, "local_ledger", return_value=ledger),
              patch.object(review_route, "author_evidence", return_value=(("claude",), {}))):
            self.assert_gate(status, phrase)

    def test_security_fix_round_cannot_inherit_an_incomplete_base(self):
        self.assert_security_chain(1, "fix round has no baseline (no-baseline)")

    def test_security_fix_round_can_inherit_a_fresh_whole_rework(self):
        self.assert_security_chain(0, "MERGE OK", fresh=True)

    def test_security_fix_round_can_inherit_a_qualified_rework(self):
        self.assert_security_chain(0, "MERGE OK", complete=True)

    def test_only_an_explicit_whole_can_follow_an_unqualified_approval(self):
        import review_route

        self.repo.settings()
        first = self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        second = self.repo.land(self.repo.unit(3, {"code.py": "first fix\n"}))
        third = self.repo.land(self.repo.unit(4, {"code.py": "last fix\n"}))
        partial = comment(report("security", "REWORK", first).replace("model=synthetic", "part=1/2"),
                          cid=101)
        mid = comment(report("security", "APPROVE", second, rulings=[ruling(101)]).replace(" model=synthetic", ""),
                      cid=102, at="2026-11-03T01:00:00Z")
        end = comment(report("security", "APPROVE", third).replace(" model=synthetic", ""),
                      cid=103, at="2026-11-04T01:00:00Z")
        release = self.repo.release([partial, mid, end])
        self.repo.receipt()
        ledger = self.repo.security_ledger([partial, mid, end])
        with (patch.object(review_route, "local_ledger", return_value=ledger),
              patch.object(review_route, "author_evidence", return_value=(("claude",), {}))):
            earlier = dict(release, headRefOid=second, comments=[partial, mid])
            ok, lines, _, _ = mc.evaluate_reviews(earlier, lambda *_: True, {"security"}, version_root=self.repo.root)
            self.assertFalse(ok)
            self.assertIn("fix round has no baseline (no-baseline)", "\n".join(lines))
            self.assert_gate(1, "fix round has no baseline (no-baseline)")
            end["body"] = end["body"].replace("Reviewer: codex", "Reviewer: codex part=1/1")
            self.assert_gate(0, "MERGE OK")

    def test_unit_with_multiple_merge_bases_leaves_its_commits_uncovered(self):
        self.repo.settings()
        left = self.repo.commit({"left.py": "left\n"})
        unit = self.repo.unit(2, {"right.py": "right\n"}, base=self.repo.base)
        right = unit["headRefOid"]
        tree = self.repo.git("rev-parse", f"{left}^{{tree}}")
        base = self.repo.git("commit-tree", tree, "-p", left, "-p", right, "-m", "Merge left")
        head = self.repo.git("commit-tree", tree, "-p", right, "-p", left, "-m", "Merge right")
        kept = self.repo.git("commit-tree", tree, "-p", head, "-m", "Unit change")
        landing = self.repo.git("commit-tree", tree, "-p", base, "-p", kept, "-m", "Land the unit")
        self.repo.git("update-ref", f"refs/heads/{self.repo.branch}", landing)
        self.assertEqual(set(self.repo.git("merge-base", "--all", base, kept).splitlines()), {left, right})
        unit.update(state="MERGED", mergeCommit={"oid": landing}, headRefOid=kept)
        self.repo.release()
        self.repo.receipt()
        status, output = self.gate(1)
        self.assertEqual(status, 1, output)
        self.assertIn(f"uncovered commit: {kept[:12]}", output)
        self.assertIn("unit #2", output)

    def test_conflict_resolution_outside_changelog_is_uncovered(self):
        self.repo.settings()
        first = self.repo.unit(2, {"code.py": "first unit\n"})
        second = self.repo.unit(3, {"code.py": "second unit\n"})
        self.repo.land(first)
        merge = self.repo.land(second, {"code.py": "resolved\n"})
        self.repo.release()
        self.repo.receipt()
        status, out = self.gate(1)
        self.assertEqual(status, 1, out)
        self.assertEqual([line for line in out.splitlines() if "uncovered commit:" in line],
                         [f"note  uncovered commit: {merge[:12]}"])

    def test_changelog_only_resolution_of_landed_units_counts(self):
        self.repo.settings()
        log = "## [Unreleased]\n\n- Existing.\n"
        self.repo.git("switch", "-q", "main")
        self.repo.base = self.repo.commit({"CHANGELOG.md": log})
        self.repo.git("switch", "-q", self.repo.branch)
        self.repo.git("merge", "-q", "--ff-only", "main")
        first = self.repo.unit(2, {"CHANGELOG.md": log + "- First.\n"})
        second = self.repo.unit(3, {"CHANGELOG.md": log + "- Second.\n"})
        self.repo.land(first)
        head = self.repo.land(second, {"CHANGELOG.md": log + "- First.\n- Second.\n"})
        release = self.repo.release()
        release["comments"].append(comment(report("docs", "APPROVE", head)))
        self.repo.receipt()
        self.assert_gate(0, "MERGE OK")

    def unread_default(self, answer):
        """The fixture's host, whose default branch lookup fails or answers without a usable name."""
        def gh(*args):
            if args[:2] == ("repo", "view"):
                if answer is None:
                    raise mc.Unknown("gh repo failed: synthetic")
                return answer
            return self.repo.gh(*args)
        return patch.object(mc, "gh", gh)

    def test_an_unread_default_branch_stops_a_release_pull_request(self):
        self.repo.settings(hosted=True)
        head = self.repo.land(self.repo.unit(2, {"CHANGELOG.md": "## [1.2.3]\n"}))
        self.repo.release([comment(report("docs", "APPROVE", head))], [{"name": "suite", "conclusion": "SUCCESS"}])
        changed = ([{"filename": "CHANGELOG.md", "status": "modified"}], self.repo.base)
        with patch.multiple(mc, compare=lambda *_: changed, tree_modes=lambda *_: {"CHANGELOG.md": mc.REGULAR},
                            auto_merge_setting=lambda *_: ("on", "project"),
                            away_covered=lambda *_: False,
                            independent_families=lambda *_, **__: fam("claude", posted={"codex"}),
                            merge_order_notes=lambda *_, **__: []):
            for answer in (None, "\n", "two words\n"):
                for options in ((), ("--independent",), ("--auto-merge",), ("--preflight",), ("--kinds",)):
                    with self.subTest(answer=answer, options=options), self.unread_default(answer):
                        status, out = self.gate(1, *options)
                        self.assertEqual(status, 2, out)
                        self.assertIn("UNKNOWN the default branch could not be read", out)
                        self.assertNotIn("MERGE OK", out)

    def test_an_unread_default_branch_gives_a_unit_no_permission(self):
        self.light_settings()
        unit = self.repo.unit(2, {"CHANGELOG.md": "- Unit.\n"})
        unit["comments"] = [comment(report("docs", "APPROVE", unit["headRefOid"]))]
        unit["statusCheckRollup"] = [{"name": "suite", "conclusion": "FAILURE"}]
        changed = ([{"filename": "CHANGELOG.md", "status": "modified"}], unit["baseRefOid"])
        with patch.multiple(mc, compare=lambda *_: changed, tree_modes=lambda *_: {"CHANGELOG.md": mc.REGULAR},
                            local_receipt=lambda *_: (True, "match")):
            self.assert_gate(1, "BLOCK checks", 2)  # a failing hosted check blocks a unit whatever receipt it has
            with self.unread_default(None):
                self.assert_gate(2, "UNKNOWN the default branch could not be read", 2)

    def test_open_units_and_the_gate_status_cannot_prove_the_full_run(self):
        self.repo.settings(hosted=True)
        self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        release = self.repo.release(checks=[{"name": mc.HOSTED_STATUS, "conclusion": "SUCCESS"}])
        self.assert_gate(1, "none reported")
        self.repo.unit(3, {"subsequent.py": "unit\n"})
        release["statusCheckRollup"].append({"name": "suite", "conclusion": "SUCCESS"})
        self.assert_gate(1, "1 open unit pull request")

    def test_full_approved_check_list_counts_only_at_the_head(self):
        import checks_list

        self.repo.settings()
        head = self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        self.repo.release()
        code, checks = self.repo.approved_checks()
        digest = checks_list.list_digest(checks)
        checks_list.write_receipt(code, head, digest)
        self.assert_gate(0, "local receipt")
        checks_list.write_receipt(code, head, checks_list.list_digest(checks[:1]))
        self.assert_gate(1, "another check list")
        checks_list.remove_receipt(code, head)
        checks_list.write_receipt(code, self.repo.base, digest)
        self.assert_gate(1, "no local receipt")

    def test_version_auto_merge_takes_the_check_list_only_where_no_hosted_check_is_reported_or_due(self):
        import checks_list

        self.repo.settings()
        head = self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        release = self.repo.release()
        code, checks = self.repo.approved_checks()
        digest = checks_list.list_digest(checks)
        checks_list.write_receipt(code, head, digest)

        def auto(status, phrase):
            with patch.multiple(mc, independent_families=lambda *_, **__: fam("claude", posted={"codex"}),
                                auto_merge_setting=lambda *_: ("on", "project"),
                                away_covered=lambda *_: False, merge_order_notes=lambda *_, **__: []):
                self.assert_gate(status, phrase, options=("--auto-merge",))

        auto(0, f"ok    checks: local receipt ({head[:12]}) of the approved check list")
        for check in ({"conclusion": "FAILURE"}, {"status": "IN_PROGRESS"}, {"conclusion": "SKIPPED"}):
            with self.subTest(check=check):
                release["statusCheckRollup"] = [dict(check, name="suite")]
                auto(1, "BLOCK checks: ")
        release["statusCheckRollup"] = []
        with patch.object(checks_list, "receipt_status", return_value=(True, "failed before: lint")):
            auto(1, "BLOCK checks: ")
        self.repo.settings(hosted=True)
        auto(1, "`hosted-ci` is on")
        self.repo.settings()
        import project_store
        project_store.write_setting(self.repo.root, "hosted-ci", "off")
        with patch.object(mc, "release_objects", wraps=mc.release_objects) as objects:
            auto(0, "AUTO-MERGE OK")
            self.assertTrue(objects.called)
        checks_list.remove_receipt(code, head)
        auto(1, "no local receipt")

    def test_version_auto_merge_waits_for_the_workflows_of_the_base_commit(self):
        import checks_list

        self.repo.settings()
        self.repo.git("switch", "-q", "main")
        self.repo.base = self.repo.commit({".github/workflows/ci.yml": "on: pull_request\n"})
        self.repo.git("switch", "-q", self.repo.branch)
        self.repo.git("merge", "-q", "--ff-only", "main")
        head = self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        self.repo.release()
        code, checks = self.repo.approved_checks()
        checks_list.write_receipt(code, head, checks_list.list_digest(checks))
        self.assert_gate(0, "local receipt")
        with patch.object(mc, "independent_families", return_value=fam("claude", posted={"codex"})):
            self.assert_gate(1, "the base commit holds files under .github/workflows", options=("--auto-merge",))

    def test_full_approved_check_list_cannot_replace_an_incomplete_batch(self):
        import checks_list

        self.repo.settings()
        head = self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        self.repo.release()
        code, checks = self.repo.approved_checks()
        checks_list.write_receipt(code, head, checks_list.list_digest(checks))
        self.repo.receipt(modules=("tests.test_other",))
        self.assert_gate(1, "does not cover tests.test_sample")

    def test_version_independence_applies_to_covered_units(self):
        self.repo.settings(hosted=True)
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        head = self.repo.land(unit)
        release = self.repo.release(checks=[{"name": "suite", "conclusion": "SUCCESS"}])
        release["comments"].append(comment(report("code", "APPROVE", head)))
        with patch.object(mc, "independent_families", side_effect=lambda data, *_args, **_kwargs:
                          fam("codex" if data["headRefOid"] == unit["headRefOid"] else "claude", posted={"codex"})):
            self.assert_gate(0, "MERGE OK")
            for option in ("--independent", "--auto-merge"):
                with self.subTest(option=option):
                    self.assert_gate(1, "BLOCK independent unit reviews: #2", options=(option,))

    def test_version_requires_the_configured_local_head_receipt_with_a_clean_batch(self):
        import checks_list

        self.repo.settings()
        head = self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        self.repo.release()
        self.repo.receipt()
        code, checks = self.repo.approved_checks()
        self.assert_gate(1, "; local receipt: no local receipt")
        checks_list.write_receipt(code, head, checks_list.list_digest(checks))
        self.assert_gate(0, "MERGE OK")


class MergeCheckTest(unittest.TestCase):
    def test_security_parts_need_every_approval_at_one_head(self):
        def part(index, total=2, head=HEAD, verdict="APPROVE"):
            body = report("security", verdict, head).replace("model=synthetic", f"model=synthetic part={index}/{total}")
            return comment(body, at=f"2026-11-02T0{index}:00:00Z")

        data = pr(comments=[comment(marker("code", "APPROVE")), part(1)])
        self.assertBlocked(data, "missing part 2/2")
        for invalid in (part(2, head=OLD), part(2, total=3), part(2, verdict="REWORK")):
            with self.subTest(report=invalid["body"].splitlines()[:2]):
                self.assertFalse(run(dict(data, comments=[*data["comments"], invalid]))[0])
        data["comments"].append(part(2))
        self.assertTrue(run(data)[0])
        refused = part(1, verdict="REWORK")
        refused["createdAt"] = "2026-11-02T03:00:00Z"
        self.assertBlocked(dict(data, comments=[*data["comments"], refused]), "security part 1/2 review: latest verdict is REWORK")

    def test_whole_approval_cannot_replace_an_unfinished_split_at_the_same_head(self):
        for kind, other in (("code", "security"), ("security", "code")):
            with self.subTest(kind=kind):
                def part(value, time):
                    body = report(kind, "APPROVE", HEAD).replace("model=synthetic", f"model=synthetic part={value}")
                    return comment(body, at=f"2026-11-02T{time}:00:00Z")

                comments = [comment(marker(other, "APPROVE")), part("1/4", "01")]
                self.assertBlocked(pr(comments=comments), "missing part 2/4")
                comments.append(part("1/1", "02"))
                self.assertBlocked(pr(comments=comments), "missing part 2/4")
                comments.extend(part(f"{index}/4", "03") for index in range(2, 5))
                self.assertTrue(run(pr(comments=comments))[0])

    def test_large_auto_merge_report_keeps_verdict_and_has_full_advisories(self):
        from contextlib import redirect_stdout

        shared = "skills/demo/scripts/" + "component/" * 15 + "feature.py"
        numbers = range(8, 28)
        current = dict(pr(), baseRefOid=BASE, baseRefName="main")
        others = {str(i): dict(pr(), baseRefName="main", files=[{"path": shared}]) for i in numbers}

        def fake(*args):
            if args[:2] == ("pr", "list"):
                return json.dumps([{"number": i} for i in numbers])
            if args[:2] == ("pr", "view"):
                return json.dumps(others.get(args[2], current))
            raise AssertionError(args)

        def invoke(*args):
            out = io.StringIO()
            families = dict(authors=("claude",), posted={"codex"}, reviews={})
            with patch.multiple(mc, gh=fake, adoption_at=lambda *_: (False, False), permission=lambda *_: True,
                                auto_merge_setting=lambda *_: ("on", "project"),
                                away_covered=lambda *_: False,
                                compare=lambda *_: ([{"filename": shared, "status": "modified"}], BASE),
                                required_kinds=lambda *_, static_diagrams=False: ({"code", "security"}, []),
                                independent_families=lambda *_, **__: families, record_gate=lambda *_: None,
                                away_receipt=lambda *_: False, route_evidence_note=lambda *_: None), \
                    patch.object(mc, "tied", return_value=("fixture", None)), redirect_stdout(out):
                code = mc.main(["7", "--repo", "demo/repo", "--auto-merge", *args])
            return code, out.getvalue()

        code, short = invoke()
        self.assertEqual(code, 0, short)
        self.assertLessEqual(len(short.encode()), 4096)
        self.assertTrue(short.startswith("AUTO-MERGE OK"))
        self.assertTrue(short.rstrip().endswith("use --full."))
        full_code, full = invoke("--full")
        self.assertEqual(code, full_code)
        self.assertEqual(full.count("both change"), len(numbers))

    def test_large_blocked_merge_keeps_every_check_and_exit_status(self):
        checks = [dict(name=f"synthetic-build-check-{i:03d}", status="COMPLETED", conclusion="FAILURE")
                  for i in range(160)]
        short = run_cli(pr(checks=checks))
        full = run_cli(pr(checks=checks), "--full")
        self.assertEqual((short.returncode, full.returncode), (1, 1))
        self.assertGreater(len(short.stdout.encode()), 4096)
        line = next(line for line in full.stdout.splitlines() if line.startswith("BLOCK checks:"))
        self.assertEqual(line.count("=FAILURE"), 160)
        self.assertIn(line, short.stdout.splitlines())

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
                            comment(report("security", "REWORK"), at="2026-11-02T01:00:00Z", cid=101),
                            comment(report("security", "APPROVE", rulings=[ruling(101)]), at="2026-11-02T04:00:00Z")])
        self.assertTrue(run(data)[0])

    def test_an_approve_after_a_legacy_rework_needs_a_reconciliation(self):
        legacy = comment(marker("security", "REWORK"), at="2026-11-02T01:00:00Z", cid=101)
        approve = comment(report("security", "APPROVE", rulings=[ruling(101)]), at="2026-11-02T04:00:00Z")
        data = pr(comments=[comment(marker("code", "APPROVE")), legacy, approve])
        self.assertBlocked(data, "security review: latest verdict is REWORK")

        def can_write(who):
            return who in WRITERS
        can_write.owner = lambda who: who == "owner"  # the admin role
        # Security review B2 of PR 530: only the owner's enumeration of at least one blocker reconciles.
        for who, body, passed in (
                ("owner", "<!-- fnl-review-reconcile source=101 blocking=1 -->\n- B1: the finding", True),
                ("bot-reviewer", "<!-- fnl-review-reconcile source=101 blocking=1 -->\n- B1: the finding", False),
                ("owner", "<!-- fnl-review-reconcile source=101 blocking=0 -->\nnone", False)):
            with self.subTest(who=who, body=body[-12:]):
                reconcile = comment(body, who=who, at="2026-11-02T02:00:00Z")
                ok, lines = mc.evaluate(pr(comments=[comment(marker("code", "APPROVE")), legacy, reconcile, approve]),
                                        can_write, adopted=False)
                self.assertEqual(ok, passed, lines)
        reconcile = comment("<!-- fnl-review-reconcile source=101 blocking=1 -->\n- B1: x", at="2026-11-02T02:00:00Z")
        self.assertBlocked(pr(comments=[comment(marker("code", "APPROVE")), legacy, reconcile, approve]),
                           "security review: latest verdict is REWORK")  # a writer check with no owner role

    def test_an_approve_before_the_reconciliation_does_not_count(self):
        # Code and security review B1 of PR 530 round 2: the enumeration counts only for reports after it.
        def can_write(who):
            return who in WRITERS
        can_write.owner = lambda who: who == "owner"
        legacy = comment(marker("security", "REWORK"), at="2026-11-02T01:00:00Z", cid=101)
        approve = comment(report("security", "APPROVE", rulings=[ruling(101)]), at="2026-11-02T02:00:00Z")
        reconcile = comment("<!-- fnl-review-reconcile source=101 blocking=1 -->\n- B1: the finding",
                            at="2026-11-02T03:00:00Z")
        ok, lines = mc.evaluate(pr(comments=[comment(marker("code", "APPROVE")), legacy, approve, reconcile]),
                                can_write, adopted=False)
        self.assertFalse(ok, lines)
        self.assertTrue(any("security review: latest verdict is REWORK" in line for line in lines), lines)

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

    def test_behind_explains_and_points_to_the_doctor_without_claiming_strictness(self):
        ok, lines = run(pr(merge_state="BEHIND"))
        self.assertFalse(ok, lines)
        notes = [line for line in lines if line.startswith("note  BEHIND")]
        self.assertEqual(len(notes), 1, lines)
        self.assertIn("uptodate_doctor.py", notes[0])
        self.assertIn("does not prove a strict", notes[0])
        self.assertEqual(mc.gate_reasons(lines), ["merge-state"])
        self.assertFalse(any(line.startswith("note  BEHIND") for line in run(pr(merge_state="DIRTY"))[1]))

    def test_behind_observation_uses_only_the_supplied_merge_state(self):
        with patch.object(mc, "gh", side_effect=AssertionError("unexpected network call")):
            for state, expected in (("BEHIND", True), ("CLEAN", False), ("UNKNOWN", None), (None, None)):
                self.assertIs(mc.behind_observation(pr(merge_state=state)), expected)
            self.assertFalse(run(pr(merge_state="BEHIND"))[0])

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

    def test_the_plain_check_filters_the_history_walk_as_posting_does(self):
        # Code review B3 of PR 557: with the ledger, a recorded REWORK stays open past an unrecorded APPROVE.
        import review_route
        rework = comment(report("code", "REWORK", OLD), cid=301)
        approve = comment(report("code", "APPROVE", rulings=[ruling(301)]), cid=302, at="2026-11-02T03:00:00Z")
        data = pr(comments=[rework, approve], body="")
        walk = review_route.history_eligibility(None, None, None, None, reviews_at=lambda named: {
            (301, "codex"): ("synthetic", "d-codex-301")} if named == OLD else {})
        ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, required={"code"}, history=walk)
        self.assertFalse(ok, lines)
        ok, _ = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, required={"code"})
        self.assertTrue(ok)  # without a readable ledger the walk stays unfiltered, as before
        for flags, expected in (([], "walk"), (["--independent"], None)):
            with self.subTest(flags=flags), \
                 patch.object(mc, "read_pull_request", return_value=dict(pr(), baseRefOid=BASE)), \
                 patch.object(mc, "writer_check", return_value=lambda who: True), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "compare", side_effect=mc.Unknown("unavailable")), \
                 patch.object(mc, "independent_families"), patch.object(mc, "ledger_walk", return_value="walk"), \
                 patch.object(mc, "evaluate", return_value=(True, ["ok    checks"])) as evaluate, \
                 patch("sys.stdout", io.StringIO()):
                mc.main(["7", "--repo", "owner/demo", "--preflight", *flags])
                self.assertEqual(evaluate.call_args.kwargs["history"], expected)

    def test_the_plain_check_counts_a_standalone_approval_that_closes_nothing(self):
        # Security review of PR 557, round 2: the ledger walk still decides which approvals close earlier blockers, but a
        # reviewer outside the plugin, posting with no review dispatch (merge-check.md rule 6), decides when its
        # APPROVE has nothing to close. One that a dispatch of another model recorded still does not count.
        import review_route
        approve = comment(report("code", "APPROVE"), cid=302, at="2026-11-02T03:00:00Z")

        def walk(records):
            return review_route.history_eligibility(None, None, None, None, reviews_at=lambda named: records)
        ok, lines = mc.evaluate(pr(comments=[approve], body=""), lambda who: who in WRITERS, adopted=False,
                                required={"code"}, history=walk({}))
        self.assertTrue(ok, lines)
        rework = comment(report("code", "REWORK", HEAD), cid=301)
        closing = comment(report("code", "APPROVE", rulings=[ruling(301)]), cid=303, at="2026-11-02T04:00:00Z")
        ok, lines = mc.evaluate(pr(comments=[rework, closing], body=""), lambda who: who in WRITERS, adopted=False,
                                required={"code"}, history=walk({}))
        self.assertFalse(ok, lines)  # a standalone APPROVE never closes an earlier REWORK in the walk
        tied = comment(report("code", "APPROVE").replace("model=synthetic", "model=gpt-other"),
                       cid=302, at="2026-11-02T03:00:00Z")
        ok, lines = mc.evaluate(pr(comments=[tied], body=""), lambda who: who in WRITERS, adopted=False,
                                required={"code"}, history=walk({(302, "codex"): ("synthetic", "d-codex-302")}))
        self.assertFalse(ok, lines)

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
        import data_root as dr
        dr.write_data("host.md", b"## Reviews\n- Rework limit: 2\n")
        first = comment(report("code", "REWORK", OLD), cid=101)
        second = comment(marker("docs", "REWORK", "c" * 40))
        ineligible = comment(marker("code", "REWORK", "e" * 40), who="visitor")
        approved = [comment(report("code", "APPROVE", rulings=[ruling(101)]), at="2026-11-02T03:00:00Z"),
                    comment(marker("security", "APPROVE"))]
        for comments, code, checkpoint in (
            ([first, ineligible], 1, False),
            ([first, second], 1, True),
            ([first, second, *approved], 0, False),
        ):
            data = dict(pr(comments=comments), baseRefOid=BASE)
            out = io.StringIO()
            with self.subTest(code=code, checkpoint=checkpoint), \
                 patch.object(mc, "gh", return_value=json.dumps(data)), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "compare", side_effect=mc.Unknown("unavailable")), \
                 patch.object(mc, "permission", side_effect=lambda repo, who: who in WRITERS), \
                 patch.object(mc, "record_gate"), patch.object(mc, "auto_merge_setting", return_value=("off", "user")), \
                 patch("sys.stdout", out):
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


class RouteEvidenceNoteTest(unittest.TestCase):
    """docs/specs/route-evidence.md part C, over a synthetic repository and a synthetic data root."""

    def setUp(self):
        import os
        from tests.data_root_fixture import account
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = account(self, root / "home")
        self.ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.ledger.parent.mkdir(parents=True, mode=0o700)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.git_env = {"PATH": os.defpath, "HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1",
                        "GIT_CONFIG_GLOBAL": os.devnull}
        self.git("init", "-q")
        self.git("config", "user.name", "Synthetic Author")
        self.git("config", "user.email", "author@example.com")
        trailer = "\n\nCo-Authored-By: Claude Opus 5.5 <noreply@example.com>"
        self.root = self.commit("Root", "2026-11-30T00:00:00+00:00")
        self.base = self.commit("Base", "2026-12-01T00:00:00+00:00")
        self.first = self.commit("Agent one" + trailer, "2026-12-02T00:00:00+00:00")
        self.owner = self.commit("Owner change", "2026-12-03T00:00:00+00:00")
        self.last = self.commit("Agent two" + trailer, "2026-12-04T00:00:00+00:00")
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        self.pr = {"baseRefOid": self.base, "headRefOid": self.last, "headRefName": "feature/synthetic"}

    def git(self, *args, **env):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True,
                              env={**self.git_env, **env}).stdout.strip()

    def commit(self, message, when):
        self.git("commit", "--allow-empty", "-qm", message, GIT_COMMITTER_DATE=when, GIT_AUTHOR_DATE=when)
        return self.git("rev-parse", "HEAD")

    def write(self, *records):
        self.ledger.write_text("".join(json.dumps(record) + "\n" for record in records))
        self.ledger.chmod(0o600)

    def dispatch(self, ident, head0, end, started="2026-12-01T12:00:00+00:00"):
        start = {"event": "start", "id": ident, "ts": started, "project": "repo", "task": "t", "kind": "implement",
                 "grade": "easy", "agent": "codex", "model": "m", "reason": "routing"}
        if head0 is not False:
            start["head0"] = head0
        return [start, {"event": "finish", "id": ident, "ts": "2026-12-05T00:00:00+00:00", "outcome": "accepted",
                        "rework_rounds": 0, "head": end}]

    def keep(self, head, branch=None):
        return {"event": "keep", "ts": "2026-12-01T12:00:00+00:00", "project": "repo", "kind": "implement",
                "level": 1, "tasks": 1, "reason": "brief-costs-more", "route_by": "table", "head": head,
                "branch": branch, "checkout_id": None, "coord_session": None}

    def named(self, *oids):
        return ("note  route evidence: %d agent commits have neither a dispatch nor a keep: " % len(oids)
                + " ".join(oid[:12] for oid in oids))

    def test_untied_agent_commits_are_named_and_owner_commits_are_not(self):
        self.write()
        self.assertEqual(mc.route_evidence_note(self.pr), self.named(self.last, self.first))

    def test_dispatch_range_ties_by_ancestry_from_head0(self):
        self.write(*self.dispatch("d1", self.base, self.last))
        self.assertIsNone(mc.route_evidence_note(self.pr))
        self.write(*self.dispatch("d1", self.first, self.last))
        self.assertEqual(mc.route_evidence_note(self.pr), self.named(self.first))
        # An older start without head0 ties by committer time.
        self.write(*self.dispatch("d1", False, self.last, started="2026-12-03T12:00:00+00:00"))
        self.assertEqual(mc.route_evidence_note(self.pr), self.named(self.first))

    def test_keep_ties_later_commits_on_its_branch(self):
        self.write(self.keep(self.base))
        self.assertIsNone(mc.route_evidence_note(self.pr))
        self.write(self.keep(self.first))
        self.assertEqual(mc.route_evidence_note(self.pr), self.named(self.first))
        # A keep below the merge base ties only through the pull request's branch key; a binding ties nothing.
        import hashlib
        branch = hashlib.sha256(b"refs/heads/feature/synthetic").hexdigest()[:12]
        bind = {"event": "bind", "ts": "2026-12-05T00:00:00+00:00", "head": self.last, "agent": "codex"}
        self.write(bind, self.keep(self.root, "0" * 12))
        self.assertEqual(mc.route_evidence_note(self.pr), self.named(self.last, self.first))
        self.write(bind, self.keep(self.root, branch))
        self.assertIsNone(mc.route_evidence_note(self.pr))

    def test_not_checked_notes(self):
        self.ledger.write_text("{\n")
        self.ledger.chmod(0o600)
        self.assertEqual(mc.route_evidence_note(self.pr), "note  route evidence: not checked (unreadable ledger)")
        self.write()
        missing = dict(self.pr, headRefOid="e" * 40)
        self.assertEqual(mc.route_evidence_note(missing), "note  route evidence: not checked (missing object)")
        with patch.object(mc, "ROUTE_COMMITS", 2):
            self.assertEqual(mc.route_evidence_note(self.pr), "note  route evidence: not checked (more than 500 commits)")
        with patch.object(mc, "ROUTE_RECORDS", 0):
            self.write(self.keep(self.base))
            self.assertEqual(mc.route_evidence_note(self.pr),
                             "note  route evidence: not checked (more than 2,000 ledger records)")

    def test_time_test_applies_only_without_head0(self):
        early = self.dispatch("d1", self.base, self.last)
        early[1]["ts"] = "2026-12-01T18:00:00+00:00"  # a finish before the range's oldest commit is no evidence with head0
        self.write(*early)
        self.assertIsNone(mc.route_evidence_note(self.pr))

    def test_missing_dispatch_objects_and_cut_listings_are_not_checked(self):
        missing = "note  route evidence: not checked (missing object)"
        self.write(*self.dispatch("d1", "e" * 40, self.last))
        self.assertEqual(mc.route_evidence_note(self.pr), missing)
        self.write(*self.dispatch("d1", self.base, "e" * 40))
        self.assertEqual(mc.route_evidence_note(self.pr), missing)
        later = self.commit("Later outside", "2026-12-05T00:00:00+00:00")
        self.write(*self.dispatch("d1", self.base, later))
        with patch.object(mc, "ROUTE_COMMITS", 3):
            self.assertEqual(mc.route_evidence_note(self.pr),
                             "note  route evidence: not checked (more than 500 commits)")

    def test_git_output_is_bounded(self):
        self.write()
        with patch.object(mc, "ROUTE_OUTPUT", 64):
            self.assertEqual(mc.route_evidence_note(self.pr), "note  route evidence: not checked (git output too large)")

    def test_a_parentless_agent_commit_is_named(self):
        self.write()
        tree = self.git("rev-parse", "HEAD^{tree}")
        orphan = self.git("commit-tree", tree, "-m", "Orphan\n\nCo-Authored-By: Claude Opus 5.5 <noreply@example.com>")
        merge = self.git("commit-tree", tree, "-p", self.last, "-p", orphan, "-m", "Merge")
        note = mc.route_evidence_note(dict(self.pr, headRefOid=merge))
        self.assertIn(orphan[:12], note)
        self.assertNotIn(merge[:12], note)

    def test_records_count_finishes_and_need_a_known_project(self):
        self.write(*self.dispatch("d1", self.base, self.last))
        with patch.object(mc, "ROUTE_RECORDS", 1):
            self.assertEqual(mc.route_evidence_note(self.pr),
                             "note  route evidence: not checked (more than 2,000 ledger records)")
        with patch.object(mc, "ledger_project", return_value=None):
            self.assertEqual(mc.route_evidence_note(self.pr), "note  route evidence: not checked (unknown project)")

    def test_project_history_does_not_exhaust_the_pull_requests_record_budget(self):
        history = [self.keep(self.root, "0" * 12)] * 1001
        for number in range(501):
            start, finish = self.dispatch(f"old-{number}", self.root, f"{number:040x}",
                                          started="2025-12-01T00:00:00+00:00")
            finish["ts"] = "2025-12-02T00:00:00+00:00"
            history.extend((start, finish))
        self.write(*history, *self.dispatch("this-pr", self.base, self.last))
        self.assertIsNone(mc.route_evidence_note(self.pr))

    def test_the_note_changes_no_verdict_exit_or_auto_merge_answer(self):
        for verdict in ((True, ["ok    checks"]), (False, ["BLOCK checks: synthetic"])):
            for flags in ([], ["--independent"], ["--auto-merge"]):
                outputs = []
                for note in (None, self.named(self.first), "note  route evidence: not checked (unreadable ledger)"):
                    out = io.StringIO()
                    with patch.object(mc, "read_pull_request", return_value=dict(pr(), baseRefOid=BASE)), \
                         patch.object(mc, "writer_check", return_value=lambda who: True), \
                         patch.object(mc, "adoption_at", return_value=(False, False)), \
                         patch.object(mc, "compare", side_effect=mc.Unknown("unavailable")), \
                         patch.object(mc, "independent_families"), \
                         patch.object(mc, "host_text", return_value=""), \
                         patch.object(mc, "evaluate", return_value=(verdict[0], list(verdict[1]))), \
                         patch.object(mc, "route_evidence_note", return_value=note), \
                         patch.object(mc, "auto_merge_setting", return_value=("on", "user")), \
                         patch.object(mc, "away_covered", return_value=False), \
                         patch.object(mc, "merge_order_notes", return_value=[]), \
                         patch.object(mc, "record_gate") as record, \
                         patch.object(mc, "away_receipt", return_value=False), patch("sys.stdout", out):
                        code = mc.main(["7", "--repo", "owner/demo", *flags])
                    lines = [line for line in out.getvalue().splitlines() if not line.startswith("note  route")]
                    outputs.append((code, lines, record.call_args.args[:6]))  # the gate's reasons and kinds
                with self.subTest(verdict=verdict[0], flags=flags):
                    self.assertEqual(outputs[1], outputs[0])
                    self.assertEqual(outputs[2], outputs[0])


class ReviewRoundsTest(unittest.TestCase):
    """docs/specs/review-rounds.md 5.3 and 6.2: the reader counts an APPROVE only when it rules exactly the open ids,
    and prints `stop due` in every deciding mode without changing the answer."""

    def setUp(self):
        from tests.data_root_fixture import account
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        account(self, Path(folder.name) / "account")

    def comments(self, approval_rulings, kind="code"):
        first = comment(report(kind, "REWORK", OLD, blockers=2), at="2026-11-02T01:00:00Z", cid=101)
        approve = comment(report(kind, "APPROVE", rulings=approval_rulings), at="2026-11-02T02:00:00Z", cid=102)
        other = "security" if kind == "code" else "code"
        return [first, approve, comment(report(other, "APPROVE"), cid=103)]

    def test_an_approve_counts_only_with_the_exact_open_ids(self):
        self.assertTrue(run(pr(comments=self.comments([ruling(101, 1), ruling(101, 2)])))[0])
        for rulings in ([ruling(101, 1)], [ruling(101, 1), ruling(101, 3)], [ruling(101, 1), ruling(101, 1)],
                        [ruling(101, 1), ruling(101, 2, disposition="soon")], [],
                        [ruling(101, 1), ruling(101, 2, "does not hold")],
                        # Security review B1 of PR 530: an approval may not leave an earlier finding blocking.
                        [ruling(101, 1), ruling(101, 2, "not fixed")], [ruling(101, 1), ruling(101, 2, "partly fixed")]):
            with self.subTest(rulings=rulings):
                ok, lines = run(pr(comments=self.comments(rulings)))
                self.assertFalse(ok, lines)
                self.assertIn("BLOCK code review: no counted verdict for this head", lines)
        # At one head the skipped approval leaves the earlier REWORK to decide.
        same = [comment(report("code", "REWORK"), at="2026-11-02T01:00:00Z", cid=101),
                comment(report("code", "APPROVE", rulings=[ruling(105)]), at="2026-11-02T02:00:00Z", cid=102),
                comment(report("security", "APPROVE"), cid=103)]
        self.assertIn("BLOCK code review: latest verdict is REWORK (2026-11-02T01:00:00Z)", run(pr(comments=same))[1])

    def test_an_omitted_source_report_keeps_the_approval_from_counting(self):
        comments = self.comments([ruling(104, 1)])
        comments.insert(1, comment(report("code", "REWORK", "c" * 40), at="2026-11-02T01:30:00Z", cid=104))
        self.assertFalse(run(pr(comments=comments))[0])
        comments[2] = comment(report("code", "APPROVE", rulings=[ruling(101, 1), ruling(101, 2), ruling(104, 1)]),
                              at="2026-11-02T02:00:00Z", cid=102)
        self.assertTrue(run(pr(comments=comments))[0])

    def test_a_carried_approval_needs_the_exact_open_ids_too(self):
        first = comment(report("code", "REWORK", "c" * 40), at="2026-11-02T01:00:00Z", cid=101)
        for rulings, passed in (([ruling(101)], True), ([], False)):
            with self.subTest(rulings=rulings):
                carried = [first, comment(report("code", "APPROVE", OLD, rulings=rulings), cid=102),
                           comment(report("security", "APPROVE", OLD), cid=103)]
                ok, lines = mc.evaluate(pr(comments=carried), lambda who: who in WRITERS, adopted=False,
                                        carry=lambda: ([HEAD, OLD], None))
                self.assertEqual(ok, passed, lines)

    def test_open_docs_ids_need_a_docs_marker(self):
        docs = comment(report("docs", "REWORK", OLD), at="2026-11-02T01:00:00Z", cid=101)
        code = comment(report("code", "APPROVE"), at="2026-11-02T03:00:00Z", cid=102)
        check = lambda comments: mc.evaluate(pr(comments=comments), lambda who: who in WRITERS, adopted=False,
                                             required={"docs"})
        ok, lines = check([docs, code])
        self.assertFalse(ok, lines)
        self.assertIn("BLOCK docs review: no counted verdict for this head", lines)
        self.assertTrue(check([docs, code, comment(report("docs", "APPROVE", rulings=[ruling(101)]), cid=103)])[0])
        self.assertTrue(check([code])[0])  # no open docs ids: the code review still covers docs

    def stalled(self, head=HEAD):
        """Two code REWORK attempts at the head with the same count, then an approval that rules the open id."""
        return [comment(report("code", "REWORK", head), at="2026-11-02T01:00:00Z", cid=101),
                comment(report("code", "REWORK", head, rulings=[ruling(101)]), at="2026-11-02T01:10:00Z", cid=102),
                comment(report("code", "APPROVE", head, rulings=[ruling(102)]), at="2026-11-02T01:20:00Z", cid=103),
                comment(report("security", "APPROVE", head), cid=104)]

    def main(self, data, *extra, receipt=False):
        data = dict(data, baseRefOid=OLD)
        out = io.StringIO()
        with patch.object(mc, "gh", return_value=json.dumps(data)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", side_effect=lambda repo, who: who in WRITERS), \
                patch.object(mc, "local_receipt", lambda head, repo, *, base: None), \
                patch.object(mc, "auto_merge_setting", return_value=("on", "project")), \
                patch.object(mc, "away_covered", return_value=False), \
                patch.object(mc, "compare", return_value=([{"filename": "x.py", "status": "modified"}], OLD)), \
                patch.object(mc, "required_kinds", return_value=({"code", "security"}, [])), \
                patch.object(mc, "independent_families", return_value=__import__(
                    "tests.merge_check_fixture", fromlist=["fam"]).fam("claude", posted={"codex"})), \
                patch.object(mc, "away_receipt", return_value=receipt), \
                patch.object(mc, "record_gate"), patch("sys.stdout", out):
            code = mc.main(["7", "--repo", "acme/demo", *extra])
        return code, out.getvalue().splitlines()

    STOP = "stop due: code attempt 1 1 blocking, attempt 2 1 blocking checkpoint=code:102"

    def test_stop_due_prints_in_every_deciding_mode_without_changing_the_answer(self):
        for extra, receipt, code, last in (
                ([], False, 0, "note  auto-merge: on (project); before asking the owner, run this check again with --auto-merge"),
                (["--ci-context", "merge-check"], False, 0, "MERGE OK: merge pinned to the head above"),
                (["--independent"], False, 0, "note  auto-merge: on (project); before asking the owner, run this check again with --auto-merge"),
                (["--independent"], True, 0, "receipt: recorded for the away lease (afk.py allows this merge for 15 minutes)"),
                (["--auto-merge"], False, 0, "AUTO-MERGE OK: merge pinned to the head above without asking")):
            with self.subTest(extra=extra, receipt=receipt):
                found, lines = self.main(pr(comments=self.stalled()), *extra, receipt=receipt)
                self.assertEqual((found, lines[-1]), (code, last), lines)
                self.assertEqual(lines.count(self.STOP), 1, lines)
                self.assertFalse(any(line.startswith("checkpoint due") for line in lines), lines)

    def test_stop_due_prints_when_blocked_or_pending_and_a_new_head_clears_it(self):
        blocked = self.stalled()[:2] + [comment(report("security", "APPROVE"), cid=104)]
        code, lines = self.main(pr(comments=blocked))
        self.assertEqual((code, lines[-1]), (1, "MERGE BLOCKED"))
        self.assertIn(self.STOP, lines)
        pending = pr(comments=self.stalled(), checks=[{"name": "validate", "status": "IN_PROGRESS"}])
        code, lines = self.main(pending, "--ci-context", "merge-check")
        self.assertEqual(code, 3, lines)
        self.assertIn(self.STOP, lines)
        code, lines = self.main(pr(comments=self.stalled(OLD)))
        self.assertEqual(code, 1, lines)
        self.assertFalse(any(line.startswith("stop due") for line in lines), lines)

    def test_stop_due_prints_for_a_reviewed_kind_outside_the_floor(self):
        # Code review B5 of PR 530: the floor is code and security, yet a stalled ui review at the head still shows.
        comments = self.stalled() + [
            comment(report("ui", "REWORK"), at="2026-11-02T02:00:00Z", cid=201),
            comment(report("ui", "REWORK", rulings=[ruling(201)]), at="2026-11-02T02:10:00Z", cid=202)]
        for extra in ([], ["--auto-merge"]):
            with self.subTest(extra=extra):
                code, lines = self.main(pr(comments=comments), *extra)
                self.assertEqual(code, 0, lines)
                self.assertEqual([line for line in lines if line.startswith("stop due")], [
                    self.STOP, "stop due: ui attempt 1 1 blocking, attempt 2 1 blocking checkpoint=ui:202"])

    def test_stop_due_beside_checkpoint_due_and_first_per_kind(self):
        comments = [comment(report("code", "REWORK", OLD), at="2026-11-02T01:00:00Z", cid=101),
                    comment(report("code", "REWORK", "c" * 40, rulings=[ruling(101)]), at="2026-11-02T01:10:00Z", cid=102),
                    comment(report("code", "REWORK", HEAD, rulings=[ruling(102)]), at="2026-11-02T01:20:00Z", cid=103),
                    comment(report("code", "REWORK", HEAD, rulings=[ruling(103)]), at="2026-11-02T01:30:00Z", cid=104),
                    comment(report("security", "REWORK", HEAD), at="2026-11-02T01:40:00Z", cid=105),
                    comment(report("security", "REWORK", HEAD, rulings=[ruling(105)]), at="2026-11-02T01:50:00Z", cid=106)]
        import data_root as dr
        dr.write_data("host.md", b"## Reviews\n- Rework limit: 3\n")
        code, lines = self.main(pr(comments=comments))
        self.assertEqual(code, 1, lines)
        self.assertEqual([line for line in lines if line.startswith(("stop due", "checkpoint due"))], [
            "stop due: code attempt 2 1 blocking, attempt 3 1 blocking checkpoint=code:103",
            "stop due: security attempt 1 1 blocking, attempt 2 1 blocking checkpoint=security:106",
            "checkpoint due: 3/3"])
        self.assertEqual(mc.gate_reasons(lines), ["rework-verdict"])


if __name__ == "__main__":
    unittest.main()
