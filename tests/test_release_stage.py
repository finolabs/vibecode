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


class ReleaseStageTest(unittest.TestCase):
    def setUp(self):
        self.repo = VersionRepository(self)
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

    def assert_stage(self, expected, missing=None):
        out = io.StringIO()
        with redirect_stdout(out):
            result = stage.main([])
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 3, lines)
        self.assertEqual(lines[0], f"stage: {expected}", lines)
        self.assertTrue(lines[1].startswith("next: "), lines)
        if missing:
            self.assertEqual(lines[2], f"missing: {missing}", lines)
        self.assertEqual(result, 2 if expected == "unknown" else 0, lines)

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
        self.assert_stage("unknown", "the batch receipt folder is missing")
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
