"""Tests for skills/review-gate/scripts/merge_check.py: the deferred checks line (docs/specs/review-scope.md I2, I4.4)."""

import importlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests.merge_check_fixture import HEAD, OLD, WRITERS, comment, mc, pr, report

BATCH = "20261211T000000Z-abcdef"
MASKED = "tests.test_x.T.test_old"


def line(lines):
    return next(entry for entry in lines if " checks:" in entry)


class DeferredLineTest(unittest.TestCase):
    """While deferred tests are on, the batch receipt at the head is the test evidence; a failing hosted check always
    blocks, and hosted checks stand in for the receipt only where hosted CI is on."""

    def evaluate(self, data, found, **extra):
        return mc.evaluate(data, lambda who: who in WRITERS, adopted=False, deferred=lambda _pr: found,
                           repo="acme/demo", **extra)

    def test_a_matching_receipt_passes_without_hosted_checks_and_lists_the_masked_ids(self):
        for hosted in (False, True):
            with self.subTest(hosted_ci=hosted):
                ok, lines = self.evaluate(pr(checks=[]), (hosted, True, f"batch {BATCH}", [MASKED]))
                self.assertTrue(ok, lines)
                self.assertEqual(line(lines), f"ok    checks: batch {BATCH} ({HEAD[:12]}); baseline-masked: {MASKED}")

    def test_unknown_hosted_data_blocks_before_any_receipt_can_count(self):
        import checks_list
        import test_summary

        shapes = {"missing": None, "null": None, "object": {}, "false": False, "text": "",
                  "invalid item": [{"name": "validate", "conclusion": "SUCCESS"}, None]}
        message = "the hosted checks could not be read"
        batch = (False, True, f"batch {BATCH}", [])
        for shape, rollup in shapes.items():
            data = dict(pr(), statusCheckRollup=rollup)
            if shape == "missing":
                del data["statusCheckRollup"]
            for auto in (False, True):
                with patch.object(mc, "hosted_expected", return_value=None):
                    for route, deferred, version in (("ordinary", None, None), ("deferred", batch, None),
                                                      ("version", None, "version")):
                        with self.subTest(shape=shape, auto=auto, route=route):
                            local = Mock(return_value=(True, "matches"))
                            evidence = Mock(return_value=deferred)
                            with self.assertRaisesRegex(mc.Unknown, message):
                                mc.evaluate(data, lambda _: True, adopted=False, need_success=auto,
                                            deferred=evidence, local_receipt=local, mode=version,
                                            full_run=("clean", "matching batch"))
                            evidence.assert_not_called()
                            local.assert_not_called()
                with self.subTest(shape=shape, auto=auto, route="version tests"), \
                        patch.object(test_summary, "checkout_code", return_value="deadbeef"), \
                        patch.object(mc, "batch_status", return_value=batch[1:]) as batch_status, \
                        patch.object(checks_list, "receipt_status", return_value=(True, "matches")) as local:
                    state, detail = mc.version_tests(Path("."), False, data, [], None, auto=auto)
                    self.assertEqual(state, "unknown")
                    self.assertIn("hosted checks could not be read", detail)
                    batch_status.assert_not_called()
                    local.assert_not_called()
            with self.subTest(shape=shape, route="checks"):
                with self.assertRaisesRegex(mc.Unknown, message):
                    mc.checks(data)
            with self.subTest(shape=shape, route="deferred checks"):
                with self.assertRaisesRegex(mc.Unknown, message):
                    mc.deferred_checks(data, batch, False, False)
            with self.subTest(shape=shape, route="auto receipt"), patch.object(mc, "hosted_expected", return_value=None):
                with self.assertRaisesRegex(mc.Unknown, message):
                    mc.auto_receipt_problem(data, (True, "matches"), root=Path("."))

    def test_no_masked_ids_print_no_masked_list(self):
        ok, lines = self.evaluate(pr(), (False, True, f"batch {BATCH}", []))
        self.assertTrue(ok, lines)
        self.assertEqual(line(lines), f"ok    checks: batch {BATCH} ({HEAD[:12]})")

    def test_a_failing_hosted_check_blocks_whatever_hosted_ci_says(self):
        failing = [{"name": "validate", "conclusion": "FAILURE"}]
        for hosted in (False, True):
            with self.subTest(hosted_ci=hosted):
                ok, lines = self.evaluate(pr(checks=failing), (hosted, True, f"batch {BATCH}", []))
                self.assertFalse(ok)
                self.assertEqual(line(lines), "BLOCK checks: validate=FAILURE (a failing hosted check blocks)")

    def test_running_hosted_checks_hold_the_receipt(self):
        running = [{"name": "validate", "status": "IN_PROGRESS"}]
        ok, lines = self.evaluate(pr(checks=running), (False, True, f"batch {BATCH}", []))
        self.assertFalse(ok)
        self.assertEqual(line(lines), "BLOCK checks: hosted checks are still running")

    def test_without_a_receipt_hosted_checks_stand_in_only_where_hosted_ci_is_on(self):
        ok, lines = self.evaluate(pr(), (False, False, "no batch receipt at this head", []))
        self.assertFalse(ok)
        self.assertEqual(line(lines), "BLOCK checks: batch receipt: no batch receipt at this head "
                                      "(hosted checks stand in only where hosted CI is on; in any language, "
                                      "`checks.py run` with the local receipt on also counts)")
        ok, lines = self.evaluate(pr(), (True, False, "no batch receipt at this head", []))
        self.assertTrue(ok, lines)
        self.assertEqual(line(lines), "ok    checks: all passed; batch receipt: no batch receipt at this head")
        ok, lines = self.evaluate(pr(checks=[]), (True, False, "no batch receipt at this head", []))
        self.assertFalse(ok)

    def test_the_approved_list_receipt_counts_as_a_batch_for_any_language(self):
        none = (False, False, "no batch receipt at this head", [])
        passed = {"local_receipt": lambda _head, _repo: (True, "matches")}
        ok, lines = self.evaluate(pr(checks=[]), none, **passed)
        self.assertTrue(ok, lines)
        self.assertEqual(line(lines), f"ok    checks: local receipt ({HEAD[:12]}) of the approved check list")
        red = (False, False, f"batch {BATCH}: new failures in tests.test_x", [])
        failing = [{"name": "validate", "conclusion": "FAILURE"}]
        running = [{"name": "validate", "status": "IN_PROGRESS"}]
        cases = {"a red batch": (pr(checks=[]), red, {}), "a failing hosted check": (pr(checks=failing), none, {}),
                 "a running hosted check": (pr(checks=running), none, {})}
        for name, (data, found, extra) in cases.items():
            with self.subTest(name):
                self.assertFalse(self.evaluate(data, found, **passed, **extra)[0])
        self.assertFalse(self.evaluate(pr(checks=[]), none, local_receipt=lambda _head, _repo: (False, "no receipt"))[0])
        self.assertFalse(self.evaluate(pr(checks=[]), none, local_receipt=lambda _head, _repo: None)[0])

    def test_auto_merge_takes_the_local_receipt_only_where_no_hosted_check_is_reported_or_due(self):
        def hosted(name="validate", **result):
            return [dict({"name": name}, **result)]
        old = [comment(report("code", "APPROVE", OLD), cid=101), comment(report("security", "APPROVE", OLD), cid=102)]
        carried = {"carry": lambda: ([HEAD, OLD], None)}
        batch, none, matches = f"batch {BATCH}", (False, False, mc.NO_RECEIPT, []), (True, "matches")
        cases = (  # name, checks, batch evidence, local receipt, why hosted checks are due, passes, extra
            ("deferred tests off", [], None, matches, None, True, {}),
            ("no batch receipt", [], none, matches, None, True, {}),
            ("a passing batch", [], (False, True, batch, []), matches, None, True, {}),
            ("the gate's own status", hosted(mc.HOSTED_STATUS, conclusion="FAILURE"), None, matches, None, True, {}),
            ("its own running status", hosted(mc.HOSTED_STATUS, status="QUEUED"), none, matches, None, True, {}),
            ("a red batch", [], (False, False, f"{batch}: new failures in tests.test_x", []), matches, None, False, {}),
            ("a blocking batch", [], (False, None, f"{batch}: baseline failures", []), matches, None, False, {}),
            ("a masked batch", [], (False, True, batch, [MASKED]), matches, None, False, {}),
            ("a failing check", hosted(conclusion="FAILURE"), None, matches, None, False, {}),
            ("a running check", hosted(status="IN_PROGRESS"), None, matches, None, False, {}),
            ("a skipped check", hosted(conclusion="SKIPPED"), None, matches, None, False, {}),
            ("hosted checks due", [], None, matches, "`hosted-ci` is on", False, {}),
            ("the mode off", [], None, None, None, False, {}),
            ("no matching receipt", [], None, (False, "no local receipt"), None, False, {}),
            ("earlier failures", [], None, (True, "failed before: lint"), None, False, {}),
            ("a carried review", [], None, matches, None, False, carried),
            ("a carried review, no batch", [], none, matches, None, False, carried),
        )
        for name, checks, evidence, receipt, due, passes, extra in cases:
            with self.subTest(name), patch.object(mc, "hosted_expected", return_value=due):
                data = pr(checks=checks, **({"comments": old} if extra else {}))
                ok, lines = self.evaluate(data, evidence, local_receipt=lambda _head, _repo: receipt,
                                          need_success=True, **extra)
                self.assertEqual(ok, passes, lines)
                if passes:
                    self.assertEqual(line(lines), f"ok    checks: local receipt ({HEAD[:12]}) of the approved check list")
                else:
                    self.assertTrue(line(lines).startswith("BLOCK checks: "), lines)
                if due:
                    self.assertIn(due, line(lines))

    def test_auto_merge_on_a_batch_alone_still_needs_a_hosted_success(self):
        skipped = [{"name": "validate", "conclusion": "SKIPPED"}]
        ok, lines = self.evaluate(pr(checks=skipped), (False, True, f"batch {BATCH}", []), need_success=True)
        self.assertFalse(ok)
        self.assertIn("no check succeeded", line(lines))
        ok, lines = self.evaluate(pr(), (False, True, f"batch {BATCH}", []), need_success=True)
        self.assertTrue(ok, lines)

    def test_a_carried_review_takes_the_receipt_at_the_final_head(self):
        carried = [comment(report("code", "APPROVE", OLD), cid=101), comment(report("security", "APPROVE", OLD), cid=102)]
        ok, lines = self.evaluate(pr(comments=carried, checks=[]), (False, True, f"batch {BATCH}", []),
                                  carry=lambda: ([HEAD, OLD], None))
        self.assertTrue(ok, lines)
        self.assertEqual(line(lines), f"ok    checks: batch {BATCH} ({HEAD[:12]})")
        ok, lines = self.evaluate(pr(comments=carried), (False, False, "no batch receipt at this head", []),
                                  carry=lambda: ([HEAD, OLD], None))
        self.assertFalse(ok, lines)
        ok, lines = self.evaluate(pr(comments=carried), (True, False, "no batch receipt at this head", []),
                                  carry=lambda: ([HEAD, OLD], None))
        self.assertTrue(ok, lines)

    def test_auto_merge_with_a_carried_review_never_counts_the_gates_own_status(self):
        # Code review B2 of PR 557: the receipt path drops no `carried`, so the gate's own status is no SUCCESS.
        carried = [comment(report("code", "APPROVE", OLD), cid=101), comment(report("security", "APPROVE", OLD), cid=102)]
        own = [{"name": "merge-check", "conclusion": "SUCCESS"}]
        ok, lines = self.evaluate(pr(comments=carried, checks=own), (False, True, f"batch {BATCH}", []),
                                  carry=lambda: ([HEAD, OLD], None), need_success=True)
        self.assertFalse(ok, lines)
        self.assertIn("no check succeeded", line(lines))

    def test_a_receipt_that_blocks_outright_is_never_replaced_by_hosted_checks(self):
        # Security review B2 of PR 557: R4 applies before hosted checks may stand in.
        for hosted in (False, True):
            with self.subTest(hosted_ci=hosted):
                ok, lines = self.evaluate(pr(), (hosted, None, f"batch {BATCH}: baseline failures in tests.test_x", []))
                self.assertFalse(ok)
                self.assertEqual(line(lines), f"BLOCK checks: batch receipt: batch {BATCH}: baseline failures in tests.test_x")

    def test_with_deferred_tests_off_the_hosted_rule_stands(self):
        ok, lines = self.evaluate(pr(checks=[]), None)
        self.assertFalse(ok)
        self.assertEqual(line(lines), "BLOCK checks: none reported")


class DeferredReceiptTest(unittest.TestCase):
    """`deferred_receipt` reads the release keys and the newest batch receipt at the head from this checkout."""

    def setUp(self):
        from tests.data_root_fixture import account
        root = Path(__file__).resolve().parent.parent
        # Keep synthetic .git/config and hooks in the run's temporary area.
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.home = account(self, base / "home")
        env = patch.dict(os.environ, {"HOME": str(self.home), "PATH": os.environ.get("PATH", "")}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        (self.home / ".finolabs/vibecode").mkdir(parents=True, exist_ok=True)
        self.repo = base / "repo"
        files = {"scripts/alpha.py": "A = 1\n", "scripts/beta.py": "B = 1\n", "tests/__init__.py": "",
                 "tests/test_alpha.py": "import alpha\n", "tests/test_beta.py": "import beta\n"}
        for relative, text in files.items():
            (self.repo / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / relative).write_text(text)
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.commit("Start")
        self.base = self.git("rev-parse", "HEAD")
        (self.repo / "scripts/alpha.py").write_text("A = 2\n")
        self.commit("Change alpha", "-a")
        self.head = self.git("rev-parse", "HEAD")
        self.git("remote", "add", "origin", "https://github.com/acme/demo.git")
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        scripts = root / "skills/review-gate/scripts"
        sys.path.insert(0, str(scripts))
        loaded = importlib.util.spec_from_file_location("test_summary_for_deferred", scripts / "test_summary.py")
        self.ts = importlib.util.module_from_spec(loaded)
        loaded.loader.exec_module(self.ts)
        self.code = self.ts.checkout_code(str(self.repo))
        self.files = [{"filename": "scripts/alpha.py", "status": "modified"}]

    def git(self, *argv):
        env = {"HOME": str(self.home), "PATH": os.defpath + ":/usr/local/bin:/opt/homebrew/bin",
               "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", *argv], cwd=self.repo, env=env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, message, *extra):
        self.git("-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.com", "commit", "-q", *extra,
                 "-m", message)

    def store(self, modules, head=None, baseline=None, clean=True, at_top=True, extra_env=False):
        self.tick = getattr(self, "tick", 0) + 1  # one second apart, so the newest batch is the last one stored
        batch = self.ts.new_batch_id(time.time() - 100 + self.tick)
        receipt = {"kind": "test-batch", "id": batch, "head": head or self.head, "checkout_id": None,
                   "clean_before": clean, "clean_after": clean, "at_top": at_top, "extra_env": extra_env,
                   "baseline": baseline, "time": int(time.time()),
                   "modules": modules}
        self.ts.store_batch(self.code, batch, receipt, {})
        return batch

    def module(self, name, result="passed", failed=(), known=(), passed_tests=None):
        return {"name": name, "result": result, "exit": 0 if result == "passed" else 1, "ran": 1,
                "failures": len(failed) + len(known), "errors": 0, "failed_ids": list(failed),
                "known_ids": list(known), "complete": result in ("passed", "failed"),
                "passed_tests": (1 if result == "passed" else 0) if passed_tests is None else passed_tests}

    def found(self, files=None, merge_base=None, head_ref="claude/unit"):
        data = dict(pr(), headRefOid=self.head, headRefName=head_ref)
        return mc.deferred_receipt(data, "acme/demo", files if files is not None else self.files,
                                   merge_base or self.base)

    def test_a_receipt_that_covers_the_selected_modules_matches(self):
        batch = self.store([self.module("tests.test_alpha")])
        self.assertEqual(self.found(), (False, True, f"batch {batch}", []))

    def test_baseline_failures_are_masked_only_against_the_merge_base(self):
        known = self.module("tests.test_alpha", "failed", known=["tests.test_alpha.T.test_old"])
        batch = self.store([known], baseline=self.base)
        self.assertEqual(self.found(), (False, True, f"batch {batch}", ["tests.test_alpha.T.test_old"]))
        batch = self.store([known], baseline="e" * 40)
        self.assertEqual(self.found(), (False, False, f"batch {batch}: its baseline is not the merge base", []))

    def test_each_gap_in_the_receipt_says_why(self):
        cases = {
            "does not cover tests.test_alpha": dict(modules=[self.module("tests.test_beta")]),
            "new failures in tests.test_alpha": dict(modules=[self.module("tests.test_alpha", "failed",
                                                                          failed=["tests.test_alpha.T.test_new"])]),
            "tests.test_alpha did not run": dict(modules=[self.module("tests.test_alpha", "timeout")]),
            "the checkout was not clean": dict(modules=[self.module("tests.test_alpha")], clean=False),
        }
        for reason, args in cases.items():
            with self.subTest(reason):
                batch = self.store(**args)
                self.assertEqual(self.found(), (False, False, f"batch {batch}: {reason}", []))

    def test_a_pass_with_no_passing_test_is_no_evidence(self):
        # Code B1, security B1 of PR 557: a zero exit with no summary, no test, only skips, or an older receipt
        # without the count does not cover the module.
        legacy = self.module("tests.test_alpha")
        del legacy["passed_tests"]
        incomplete = dict(self.module("tests.test_alpha"), complete=False)
        for case in (self.module("tests.test_alpha", passed_tests=0), legacy, incomplete):
            with self.subTest(case=case):
                batch = self.store([case])
                self.assertEqual(self.found(), (False, False, f"batch {batch}: no test passed in tests.test_alpha", []))

    def test_only_a_run_at_the_top_level_with_the_standard_environment_counts(self):
        # Security B3 of PR 557: another working folder or extra environment names, or an older receipt without them.
        reason = "not run at the checkout's top level with the standard environment"
        for launch in (dict(at_top=False), dict(extra_env=True), dict(at_top=None, extra_env=None)):
            with self.subTest(launch=launch):
                batch = self.store([self.module("tests.test_alpha")], **launch)
                self.assertEqual(self.found(), (False, False, f"batch {batch}: {reason}", []))

    def test_a_release_blocks_on_a_baseline_failure_in_a_module_it_touches(self):
        # Code B5, security B2 of PR 557 (review-scope.md I5.5, R4): touched blocks, untouched is listed.
        old = "tests.test_beta.T.test_old"
        modules = [self.module("tests.test_alpha"), self.module("tests.test_beta", "failed", known=[old])]
        batch = self.store(modules, baseline=self.base)
        self.assertEqual(self.found(head_ref="dev/v1.2.0"), (False, True, f"batch {batch}", [old]))
        beta = [{"filename": "scripts/beta.py", "status": "modified"}]
        self.assertEqual(self.found(beta, head_ref="dev/v1.2.0"),
                         (False, None, f"batch {batch}: baseline failures in tests.test_beta, which the release touches",
                          []))

    def test_a_partial_release_receipt_with_a_touched_baseline_failure_still_blocks(self):
        # Security round 2 B2 of PR 557: a module stopped or omitted never turns R4 into a coverage mismatch that
        # green hosted checks could replace.
        project_store = importlib.import_module("project_store")
        project_store.write_setting(self.repo, "hosted-ci", "on")
        old = "tests.test_beta.T.test_old"
        beta = [{"filename": "scripts/beta.py", "status": "modified"}]
        failed = self.module("tests.test_beta", "failed", known=[old])
        for modules in ([self.module("tests.test_alpha", "stopped"), failed], [failed]):
            with self.subTest(modules=[m["name"] + ":" + m["result"] for m in modules]):
                batch = self.store(modules, baseline=self.base)
                found = self.found(beta, head_ref="dev/v1.2.0")
                reason = f"batch {batch}: baseline failures in tests.test_beta, which the release touches"
                self.assertEqual(found, (True, None, reason, []))
                data = dict(pr(), headRefOid=HEAD, headRefName="dev/v1.2.0")
                ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, deferred=lambda _pr: found,
                                        repo="acme/demo")
                self.assertFalse(ok, lines)
                self.assertEqual(line(lines), f"BLOCK checks: batch receipt: {reason}")

    def test_a_release_receipt_at_the_retention_cutoff_still_blocks_with_green_hosted_checks(self):
        # Code and security round 4 B1 of PR 557: a legacy receipt of another head in the same second never prunes
        # the only release receipt, so R4 still blocks and hosted checks never stand in.
        project_store = importlib.import_module("project_store")
        project_store.write_setting(self.repo, "hosted-ci", "on")
        old = "tests.test_beta.T.test_old"
        beta = [{"filename": "scripts/beta.py", "status": "modified"}]
        now = time.time()
        release = self.ts.new_batch_id(now - 3600)
        start = self.ts._batch_time(release) * 10 ** 9
        failed = self.module("tests.test_beta", "failed", known=[old])
        receipt = {"kind": "test-batch", "id": release, "head": self.head, "checkout_id": None, "clean_before": True,
                   "clean_after": True, "at_top": True, "extra_env": False, "baseline": self.base,
                   "time": int(now), "time_ns": start + 500, "modules": [failed]}
        self.ts.store_batch(self.code, release, receipt, {}, now=now)
        for index in range(19):
            batch = self.ts.new_batch_id(now - 1800 + index)
            self.ts.store_batch(self.code, batch, dict(receipt, id=batch, head=self.base,
                                                       time_ns=int(now - 1800 + index) * 10 ** 9), {}, now=now)
        legacy = release[:17] + "000000"
        other = {key: value for key, value in receipt.items() if key != "time_ns"}
        self.ts.store_batch(self.code, legacy, dict(other, id=legacy, head=self.base), {}, now=now)
        self.assertEqual(self.ts.batch_at(self.code, self.head)["id"], release)
        found = self.found(beta, head_ref="dev/v1.2.0")
        reason = f"batch {release}: baseline failures in tests.test_beta, which the release touches"
        self.assertEqual(found, (True, None, reason, []))
        data = dict(pr(), headRefOid=HEAD, headRefName="dev/v1.2.0")
        ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, deferred=lambda _pr: found,
                                repo="acme/demo")
        self.assertFalse(ok, lines)
        self.assertEqual(line(lines), f"BLOCK checks: batch receipt: {reason}")

    def test_an_overfull_batch_store_blocks_with_green_hosted_checks(self):
        # Code round 5 B1 of PR 557: a store with more batches than the lookup reads decides nothing, and hosted checks
        # never stand in for it, so a release receipt it might hide can never be skipped.
        project_store = importlib.import_module("project_store")
        project_store.write_setting(self.repo, "hosted-ci", "on")
        self.store([self.module("tests.test_alpha")])
        folder = self.home / ".finolabs/vibecode/state/test-batches" / self.code
        now = time.time()
        for index in range(2 * self.ts.KEEP_COUNT):
            (folder / self.ts.new_batch_id(now - 7200 + index)).mkdir(mode=0o700)
        found = self.found()
        reason = "the batch store holds more receipts than it keeps; run `heavy_run.py run --batch` at this head"
        self.assertEqual(found[1:], (None, reason, []))
        data = dict(pr(), headRefOid=HEAD)
        ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, deferred=lambda _pr: found,
                                repo="acme/demo")
        self.assertFalse(ok, lines)
        self.assertEqual(line(lines), f"BLOCK checks: batch receipt: {reason}")

    def test_no_receipt_at_the_head(self):
        self.store([self.module("tests.test_alpha")], head=self.base)
        importlib.import_module("project_store").write_setting(self.repo, "deferred-tests", "on")
        self.assertEqual(self.found(), (False, False, "no batch receipt at this head", []))

    def test_tied_newest_receipts_block_with_green_hosted_checks(self):
        project_store = importlib.import_module("project_store")
        project_store.write_setting(self.repo, "hosted-ci", "on")
        now = time.time()
        for index, module in enumerate((self.module("tests.test_alpha"), self.module(
                "tests.test_alpha", "failed", failed=["tests.test_alpha.T.test_new"]))):
            batch = self.ts.new_batch_id(now - index)
            receipt = {"id": batch, "head": self.head, "time_ns": int(now * 10 ** 9), "modules": [module],
                       "clean_before": True, "clean_after": True, "at_top": True, "extra_env": False}
            self.ts.store_batch(self.code, batch, receipt, {})
        for setting in (None, "on"):
            with self.subTest(setting=setting):
                if setting:
                    project_store.write_setting(self.repo, "deferred-tests", setting)
                data = dict(pr(), headRefOid=self.head)
                found = self.found()
                self.assertIsNone(found[1])
                ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False,
                                        deferred=lambda _pr: found, repo="acme/demo")
                self.assertFalse(ok, lines)
                self.assertEqual(line(lines), "BLOCK checks: batch receipt: "
                                 "two batch receipts share the latest completion time at this head")

    def test_a_release_branch_needs_every_test_module(self):
        self.store([self.module("tests.test_alpha")])
        found = self.found(head_ref="dev/v1.2.0")
        self.assertEqual(found[:2], (False, False))
        self.assertIn("does not cover tests.test_beta", found[2])

    def test_hosted_ci_and_deferred_tests_come_from_the_approved_settings(self):
        project_store = importlib.import_module("project_store")
        self.store([self.module("tests.test_alpha")])
        project_store.write_setting(self.repo, "hosted-ci", "on")
        self.assertEqual(self.found()[0], True)
        project_store.write_setting(self.repo, "deferred-tests", "off")
        self.assertIsNone(self.found())

    def test_the_plain_ledger_walk_reads_only_a_checkout_of_the_repository(self):
        # Code review B3 of PR 557: no ledger, or another repository's checkout, leaves the walk unfiltered.
        self.assertIsNone(mc.ledger_walk("acme/demo"))
        ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        ledger.write_text("")
        ledger.chmod(0o600)
        self.assertTrue(callable(mc.ledger_walk("acme/demo")))
        self.assertIsNone(mc.ledger_walk("acme/other"))

    def test_by_default_a_head_without_a_receipt_keeps_the_hosted_rule(self):
        # The batch runner starts only Python unittest modules: a repository in another language has no receipt.
        self.assertIsNone(self.found())
        self.assertIsNone(self.found(head_ref="dev/v1.2.0"))

    def test_by_default_a_receipt_at_the_head_still_decides(self):
        self.store([self.module("tests.test_alpha", "failed", failed=["tests.test_alpha.T.test_new"])])
        self.assertEqual(self.found()[:2], (False, False))

    def test_another_origin_or_no_checkout_leaves_the_hosted_rule(self):
        self.git("remote", "set-url", "origin", "https://github.com/acme/other.git")
        self.assertIsNone(self.found())



if __name__ == "__main__":
    unittest.main()
