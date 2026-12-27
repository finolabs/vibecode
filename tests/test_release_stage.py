"""Release stages from a local commit graph, private receipts and synthetic pull requests."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from tests.merge_check_fixture import VersionRepository, comment, mc, report
import release_stage as stage


SCALE = {
    "users-and-load": "Now under 100 users and light load. Expected under 200 users and light load.",
    "stage": "internal use",
    "failure-cost": "cheap to undo",
    "simple-answer": "Keep one integration branch.",
    "revisit-when": "Two teams need separate release dates.",
}


class ReleaseStageTest(unittest.TestCase):
    def setUp(self):
        self.repo = VersionRepository(self, {"CLAUDE.md": "Diagram sources: static\n"})
        self.repo.settings()
        self.hosted_head = self.repo.base
        self.enterContext(patch.object(Path, "cwd", return_value=self.repo.root))
        self.enterContext(patch.object(stage, "gate", mc))
        self.enterContext(patch.multiple(mc, gh=self.gh, permission=lambda *_: True,
                                        adoption_at=lambda *_: (False, False), ledger_walk=lambda *_: None))
        self.code = stage.test_summary.checkout_code(str(self.repo.root))

    def gh(self, *args):
        if args == ("api", f"repos/{self.repo.slug}/git/ref/heads/{self.repo.branch}", "--jq", ".object.sha"):
            if self.hosted_head is None:
                raise mc.Unknown("the hosted ref lookup failed")
            return self.hosted_head + "\n"
        return self.repo.gh(*args)

    def assert_stage(self, expected, missing=None, next_action=None):
        out = io.StringIO()
        with redirect_stdout(out):
            result = stage.main([])
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 3, lines)
        self.assertEqual(lines[0], f"stage: {expected}", lines)
        self.assertTrue(lines[1].startswith("next: "), lines)
        if next_action:
            self.assertEqual(lines[1], f"next: {next_action}", lines)
        if missing:
            self.assertEqual(lines[2], f"missing: {missing}", lines)
        self.assertEqual(result, 2 if expected == "unknown" else 0, lines)

    def enable_scale(self):
        stage.project_store.write_setting(self.repo.root, "release-scale", SCALE)

    def advisories(self, expected_stage="build", *, machine=False):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(stage.main(["--json"] if machine else []), 0)
        if machine:
            report = json.loads(out.getvalue())
            self.assertEqual(report["stage"], expected_stage)
            saved = json.loads(stage.data_root.read_data(f"state/release-stage/{self.code}.json"))
            self.assertNotIn("over", saved)
            return report.get("over", [])
        self.assertEqual(out.getvalue().splitlines()[0], f"stage: {expected_stage}")
        return [line.removeprefix("over: ") for line in out.getvalue().splitlines() if line.startswith("over: ")]

    def test_only_a_light_unit_without_reviews_due_skips_unit_review(self):
        self.repo.commit({"AGENTS.md": "# Repository instructions\n"})
        unit = self.repo.unit(2, {"auth/login.py": "line\n" * 2000})
        unit["comments"] = []
        self.assert_stage("unit-review")
        stage.project_store.write_setting(self.repo.root, "unit-review", "light")
        self.assert_stage("unit-merge", "passing build or syntax check at the unit head")
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        self.assert_stage("unit-merge", "unit merges")
        unit["body"] = "<!-- fnl-router depth=MIN trigger=none add=code -->"
        self.assert_stage("unit-review")
        unit["body"] = ""
        self.assert_stage("unit-merge", "unit merges")
        unit["body"] = "Unit review level: Large"
        self.assert_stage("unit-review")

    def test_open_rework_keeps_light_units_in_unit_review(self):
        self.repo.commit({"AGENTS.md": "# Repository instructions\n"})
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["statusCheckRollup"] = [{"name": "build", "conclusion": "SUCCESS"}]
        unit["comments"].append(comment(report("docs", "REWORK", unit["baseRefOid"])))
        self.assert_stage("unit-merge")
        stage.project_store.write_setting(self.repo.root, "unit-review", "light")
        self.assert_stage("unit-review")

    def test_size_exceeds_limit_and_stays_advisory(self):
        self.enable_scale()
        unit = self.repo.unit(2, {"large.py": "line\n" * 1501})
        unit["isDraft"] = True
        expected = ["#2 changes 1501 lines (PR size limit 1500)."]
        self.assertEqual(self.advisories(), expected)
        self.assertEqual(self.advisories(machine=True), expected)
        unit["isDraft"] = False
        self.assertEqual(self.advisories("unit-merge"), expected)

    def test_size_at_limit_stays_quiet(self):
        self.enable_scale()
        self.repo.unit(2, {"at_limit.py": "line\n" * 1500})["isDraft"] = True
        self.assertEqual(self.advisories(), [])

    def test_unforeseen_advisory_error_preserves_stage_report(self):
        self.repo.unit(2, {"large.py": "line\n" * 1501})["isDraft"] = True
        for args in ([], ["--json"]):
            with self.subTest(args=args), patch.object(stage.time, "time", return_value=1800000000):
                baseline, failed = io.StringIO(), io.StringIO()
                with patch.object(stage.project_store, "read_release_scale", return_value=None), redirect_stdout(baseline):
                    expected = stage.main(args)
                self.assertEqual(expected, 0)

                def broken(*args):
                    args[-1].append("partial advisory")
                    raise RuntimeError("unforeseen advisory error")

                with patch.object(stage.project_store, "read_release_scale", return_value=SCALE), \
                        patch.object(stage, "proportion", side_effect=broken), redirect_stdout(failed):
                    self.assertEqual(stage.main(args), expected)
                self.assertEqual(failed.getvalue(), baseline.getvalue())

    def test_unknown_test_scope_for_one_unit_preserves_other_advisories(self):
        self.enable_scale()
        for number in (2, 3, 4):
            self.repo.unit(number, {f"unit_{number}.py": "line\n" * 1501})["isDraft"] = True

        def test_scope(root, git, unit, paths, merge_base, head):
            if unit["number"] == 3:
                raise mc.Unknown("unit test scope unavailable")
            return f"#{unit['number']} test scope warning."

        with patch.object(stage, "excess_tests", side_effect=test_scope):
            self.assertEqual(self.advisories(), [
                "#2 changes 1501 lines (PR size limit 1500).",
                "#2 test scope warning.",
                "#3 changes 1501 lines (PR size limit 1500).",
                "#4 changes 1501 lines (PR size limit 1500).",
                "#4 test scope warning.",
            ])

    def test_a_pure_rename_does_not_count_as_changed_lines(self):
        self.enable_scale()
        contents = "line\n" * 1501
        before = self.repo.commit({"old.py": contents})
        self.hosted_head = before
        unit = self.repo.unit(2, {"new.py": contents})
        self.repo.git("switch", "-q", unit["headRefName"])
        self.repo.git("rm", "-q", "old.py")
        self.repo.git("commit", "-qm", "Finish rename")
        unit.update(headRefOid=self.repo.git("rev-parse", "HEAD"), isDraft=True, body="Planned changed lines: 0")
        self.repo.git("switch", "-q", self.repo.branch)
        self.assertEqual(self.advisories(), [])

    def test_test_plan_excess_uses_head_selection(self):
        self.enable_scale()
        unit = self.repo.unit(2, {"new.py": "value = 1\n", "tests/test_new.py": "# covers new.py\n"})
        unit.update(isDraft=True, body="Planned test modules: 7\nRepository-required extra modules: 1")
        self.assertEqual(self.advisories(), ["#2 plans 6 test modules after required extras (1 selected)."])

    def test_test_plan_allows_required_extras_and_small_differences(self):
        self.enable_scale()
        unit = self.repo.unit(2, {"new.py": "value = 1\n", "tests/test_new.py": "# covers new.py\n"})
        for body in ("Planned test modules: 7\nRepository-required extra modules: 2",
                     "Planned test modules: 7\nPlanned test modules: 8",
                     "Planned test modules: 2\nRepository-required extra modules: 3",
                     "Planned test modules: 7\nRepository-required extra modules: unknown",
                     "Planned test modules: 7\nTest plan base: bad",
                     "Planned test modules: unknown"):
            with self.subTest(body=body):
                unit.update(isDraft=True, body=body)
                self.assertEqual(self.advisories(), [])

    def test_release_unit_count_includes_landed_pull_requests(self):
        self.enable_scale()
        landed = self.repo.unit(2, {"first.py": "first\n"})
        self.repo.git("merge", "-q", "--no-ff", "-m", "Merge pull request #2 from demo/unit-2", landed["headRefName"])
        landed["state"] = "MERGED"
        self.repo.unit(3, {"second.py": "second\n"})["isDraft"] = True
        self.repo.release([])["body"] = "Planned units: 1"
        self.assertEqual(self.advisories(), ["release has at least 2 units (1 planned)."])

    def test_release_unit_count_at_plan_stays_quiet(self):
        self.enable_scale()
        self.repo.unit(2, {"one.py": "one\n"})["isDraft"] = True
        self.repo.release([])["body"] = "Planned units: 1"
        self.assertEqual(self.advisories(), [])

    def test_release_unit_count_before_release_pull_request_uses_the_agreed_plan(self):
        self.enable_scale()
        self.repo.unit(2, {"one.py": "one\n"}).update(isDraft=True, body="Planned units: 1")
        other = self.repo.unit(3, {"two.py": "two\n"})
        self.assertEqual(self.advisories(), ["release has at least 2 units (1 planned)."])
        other["body"] = "Planned units: 2"
        self.assertEqual(self.advisories(), [])

    def test_unit_grows_past_its_plan(self):
        self.enable_scale()
        unit = self.repo.unit(2, {"new.py": "two\nlines\n"})
        unit.update(isDraft=True, body="Planned changed lines: 1")
        self.assertEqual(self.advisories(), ["#2 changes 2 lines (1 planned)."])

    def test_unit_within_its_plan_stays_quiet(self):
        self.enable_scale()
        unit = self.repo.unit(2, {"new.py": "one\n"})
        unit.update(isDraft=True, body="Planned changed lines: 1")
        self.assertEqual(self.advisories(), [])

    def test_small_pull_requests_in_the_same_area_can_join(self):
        self.enable_scale()
        self.repo.unit(2, {"src/area/first.py": "one\n"})["isDraft"] = True
        self.repo.unit(3, {"src/area/second.py": "two\n"})["isDraft"] = True
        self.assertEqual(self.advisories(), ["#2 and #3 touch the same area. Consider joining them."])

    def test_small_pull_requests_outside_the_same_area_stay_quiet(self):
        self.enable_scale()
        self.repo.unit(2, {"src/one/first.py": "one\n"})["isDraft"] = True
        self.repo.unit(3, {"src/two/second.py": "two\n"})["isDraft"] = True
        self.repo.unit(4, {"src/one/large.py": "line\n" * 1500})["isDraft"] = True
        self.assertEqual(self.advisories(), [])

    def test_missing_scale_leaves_all_checks_quiet(self):
        unit = self.repo.unit(2, {"large.py": "line\n" * 1501})
        unit.update(isDraft=True, body="Planned changed lines: 1\nPlanned test modules: 50")
        self.assertEqual(self.advisories(), [])
        self.enable_scale()
        with patch.object(stage.project_store, "read_release_scale", return_value=None):
            self.assertEqual(self.advisories(machine=True), [])

    def test_release_replay_flags_the_large_gate_and_keeps_the_small_unit_quiet(self):
        # Replay the recorded release counts in a disposable repository, including the fix-specific test delta.
        self.enable_scale()
        original = {"gate.py": "gate\n" * 5606, "tests/test_original.py": "# covers gate.py\n"}
        gate = self.repo.unit(2, original)
        before_fix = gate["headRefOid"]
        self.repo.git("switch", "-q", gate["headRefName"])
        changed = {f"tests/test_fix_{i}.py": "# covers fix.py\n" for i in range(23)}
        gate.update(headRefOid=self.repo.commit(changed), isDraft=True,
                    body=f"Planned test modules: 98\nTest plan base: {before_fix}")
        self.repo.git("switch", "-q", self.repo.branch)
        small = self.repo.unit(3, {"docs/notes.md": "line\n" * 243})
        small.update(body="Planned changed lines: 243", isDraft=True)
        self.assertEqual(self.advisories(), [
            "#2 changes 5630 lines (PR size limit 1500).",
            "#2 plans 98 test modules after required extras (23 selected).",
        ])

    def test_unit_bases_do_not_choose_the_release_head(self):
        older = self.repo.unit(2, {"older.py": "older\n"})
        older["isDraft"] = True
        head = self.repo.land(self.repo.unit(3, {"landed.py": "landed\n"}))
        newer = self.repo.unit(4, {"newer.py": "newer\n"})
        self.repo.git("update-ref", f"refs/remotes/origin/{self.repo.branch}", self.repo.base)
        self.hosted_head = head

        for release_open in (False, True):
            if release_open:
                self.repo.release([])
                self.hosted_head = None  # The release PR already gives the head.
            for older_base, newer_base in ((head, head), (self.repo.base, head), (self.repo.base, self.repo.base)):
                with self.subTest(release_open=release_open, older_base=older_base, newer_base=newer_base):
                    older["baseRefOid"], newer["baseRefOid"] = older_base, newer_base
                    self.assert_stage("build", "draft unit pull requests")
                    saved = json.loads(stage.data_root.read_data(f"state/release-stage/{self.code}.json"))
                    self.assertEqual(saved["head"], head)
                    self.assertEqual(saved["counts"], {"units": 2, "uncovered": 0})

    def test_unavailable_hosted_release_head_is_unknown(self):
        self.repo.unit(2, {"code.py": "unit\n"})
        for head in (None, "", "not-a-sha"):
            with self.subTest(head=head):
                self.hosted_head = head
                self.assert_stage("unknown", "the hosted release branch head could not be read")

        self.repo.release([])["headRefOid"] = ""
        self.assert_stage("unknown", "the release head or base could not be read")

    def test_release_head_missing_locally_is_unknown(self):
        self.repo.unit(2, {"code.py": "unit\n"})
        self.hosted_head = "f" * 40
        self.assert_stage("unknown", "the local release commits could not be read")
        self.repo.release([])["headRefOid"] = self.hosted_head
        self.assert_stage("unknown", "the local release commits could not be read")

    def test_pending_hosted_checks_wait_without_a_batch_folder(self):
        self.repo.settings(hosted=True)
        self.repo.commit({"code.py": "change\n"})
        self.repo.release([], checks=[{"name": "suite", "status": "IN_PROGRESS"}])
        self.assert_stage("version-test", "hosted checks are still running", "Wait for hosted checks to finish.")

    def test_stages_follow_the_release_evidence(self):
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["isDraft"] = True
        self.assert_stage("build")
        review = unit["comments"].pop()
        unit["isDraft"] = False
        self.assert_stage("unit-review")
        unit["comments"].append(review)
        self.assert_stage("unit-merge")
        head = self.repo.land(unit)
        release = self.repo.release([])
        self.assert_stage("unknown", "the batch receipt folder is missing",
                          "Run `heavy_run.py run --batch` with the full test module list at this head.")
        self.repo.receipt(unit["headRefOid"])
        self.assert_stage("version-test")
        self.repo.receipt(failed=True)
        self.assert_stage("test-fix")
        self.repo.receipt()
        self.assert_stage("version-security")
        release["comments"] = [comment(report("security", "REWORK", head))]
        self.assert_stage("security-fix")
        release["comments"] = [comment(report("security", "APPROVE", head))]
        self.assert_stage("release")

        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(stage.main(["--repo", self.repo.slug, "--json"]), 0)
        printed = json.loads(out.getvalue())
        path = f"state/release-stage/{self.code}.json"
        saved = json.loads(stage.data_root.read_data(path))
        self.assertEqual(saved, {key: printed[key] for key in ("stage", "time", "head", "version", "counts")})
        self.assertEqual((saved["head"], saved["version"]), (head, "v1.2.3"))
        self.assertEqual(saved["counts"], {"units": 0, "uncovered": 0})
        self.assertEqual((stage.data_root.consent_root() / path).stat().st_mode & 0o777, 0o600)

    def test_doubts_have_fixed_unknown_reasons(self):
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        head = self.repo.land(unit)
        self.repo.release([])
        self.repo.git("branch", "dev/v1.2.4", head)
        self.assert_stage("unknown", "more than one release branch is open")
        with patch.object(stage.project_store, "release_project_settings", return_value=("unreadable", {})):
            self.assert_stage("unknown", "the project settings could not be verified")
        self.repo.git("branch", "-D", "dev/v1.2.4")
        self.repo.pulls[1]["headRefOid"] = "f" * 40
        self.assert_stage("unknown")

    def test_version_requires_docs_and_ui_for_a_covered_diagram(self):
        unit = self.repo.unit(2, {"docs/diagrams/sample.html": "<p>Example</p>\n"})
        unit_head = unit["headRefOid"]
        unit["comments"] = [comment(report(kind, "APPROVE", unit_head), cid=cid)
                            for cid, kind in enumerate(("docs", "ui"), 101)]
        head = self.repo.land(unit)
        release = self.repo.release([])
        self.repo.receipt()
        self.assert_stage("version-security", "counted approvals for security, docs, ui")
        release["comments"].append(comment(report("security", "APPROVE", head), cid=201))
        self.assert_stage("version-security", "counted approvals for docs, ui")
        release["comments"].append(comment(report("docs", "APPROVE", head), cid=202))
        self.assert_stage("version-security", "counted approvals for ui")
        release["comments"].append(comment(report("ui", "APPROVE", head), cid=203))
        self.assert_stage("release", "none")

    def test_security_fix_waits_for_every_part_at_the_current_head(self):
        head = self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        first = comment(report("security", "REWORK", head).replace("model=synthetic", "part=1/2"), cid=101)
        release = self.repo.release([first])
        self.repo.receipt()
        self.assert_stage("version-security", "missing part 2/2")
        fix = self.repo.unit(3, {"code.py": "fix\n"})
        fix["headRefName"] = "security-fix/v1.2.3/finding"
        self.assert_stage("version-security", "missing part 2/2")
        second = comment(report("security", "APPROVE", head).replace("model=synthetic", "part=2/2"))
        release["comments"].append(second)
        self.assert_stage("security-fix")
        fix["state"] = "CLOSED"
        self.repo.land(self.repo.unit(4, {"code.py": "fixed\n"}))
        self.repo.release([first, second])
        self.repo.receipt()
        self.assert_stage("version-security")

    def test_unreadable_batch_does_not_leave_a_stale_success(self):
        self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        self.repo.release()
        self.repo.receipt()
        self.assert_stage("release")
        path = f"{stage.test_summary.BATCHES}/{self.code}/{stage.test_summary.new_batch_id()}"
        with stage.data_root.data_folder(path, private=True, create=True) as folder:
            stage.data_root.atomic_write(folder, "batch.json", b"{")
        self.assert_stage("unknown", "the full test result could not be read")

    def test_full_checks_run_with_hosted_ci_off_opens_security_in_stage_and_router(self):
        import review_route

        self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        release = self.repo.release([])
        code, approved = self.repo.approved_checks()
        script = Path(__file__).resolve().parents[1] / "skills/verify/scripts/checks.py"
        spec = importlib.util.spec_from_file_location("version_fixture_checks", script)
        checks = importlib.util.module_from_spec(spec)
        with patch.object(sys, "path", sys.path[:]):
            spec.loader.exec_module(checks)
        with (patch.object(checks, "repository", return_value=(self.repo.root, code)),
              patch.object(checks, "run_one", return_value=0) as run):
            self.assertEqual(checks.run(False, None, report=[]), 0)
        self.assertEqual([call.args[:2] for call in run.call_args_list], [(name, argv) for name, argv in approved])
        self.assert_stage("version-security")
        context = mc.release_context(self.repo.slug)
        self.assertEqual(review_route.version_route(mc, self.repo.slug, context, release, {"security"}), (None, []))
