"""Verification, receipt privacy and delegated acceptance on synthetic repositories."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('package_verify', SCRIPTS / 'verify_claim.py')
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)
LEDGER = ROOT / 'skills/delegate/scripts/ledger.py'

# heavy_run.py with the load and memory gates read as healthy, so only the machine-wide lock decides a start.
GATES_OPEN = ('import sys\nsys.path.insert(0, %r)\nimport heavy_run as h\n'
              'h.memory_gates_available = lambda: False\nh.read_load = lambda: 1.0\nh.read_free_gb = lambda: 8.0\n'
              'sys.exit(h.main())\n')
# A command-line run of a verify_claim.py copy that launches its tests through that wrapper.
CLI = ('import importlib.util, sys\nfrom pathlib import Path\n'
       'spec = importlib.util.spec_from_file_location("verify_cli", sys.argv[1])\n'
       'module = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(module)\n'
       'module.HEAVY = Path(%r)\nsys.argv = sys.argv[1:]\nsys.exit(module.main())\n')
# A brief test that logs its label and whether the heavy-job lock was held for it while it ran: exclusively, or, for
# a light command since the light slots (4ad7f5e4), shared through a light slot that records the label.
HELD = ('import os, sys\nsys.path.insert(0, %r)\nimport heavy_run\nfd = heavy_run.open_lock()\n'
        'who = heavy_run.read_record(fd)\nos.close(fd)\n'
        'held = heavy_run.lock_state() == "held" and bool(who) and who["label"] == sys.argv[2]\n'
        'for i in range(1, heavy_run.SLOT_MAX + 1):\n'
        '    if heavy_run.slot_held(i):\n'
        '        fd = heavy_run.open_record(heavy_run.SLOT_NAME %% i)\n'
        '        try:\n'
        '            who = heavy_run.read_record(fd)\n'
        '            held = held or bool(who and who["label"] == sys.argv[2])\n'
        '        finally:\n'
        '            os.close(fd)\n'
        'open(sys.argv[1], "a").write("%%s %%s\\n" %% (sys.argv[2], held))\n')


NEXT_STEP = ('Next: run the same command again, without --again (tests that passed at this head are reused); after the '
             'third WAIT in a row, commit, report the receipt as pending and leave the check to the coordinator.')


class VerificationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = account(self, self.root / 'home')
        self.checkout = self.root / 'checkout'
        self.checkout.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.email', 'author@example.com')
        self.git('config', 'user.name', 'Synthetic Author')
        (self.checkout / 'target.txt').write_text('before\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'Create fixture')
        self.base = self.git('rev-parse', 'HEAD')
        (self.checkout / 'target.txt').write_text('added guard\n')
        self.git('commit', '-qam', 'Add guard')
        self.head = self.git('rev-parse', 'HEAD')
        self.dispatch = 'd20261107-000000-abcd'
        self.brief = {'scope': ['target.txt'], 'tests': [[sys.executable, '-c', 'print("one test passed")']],
                      'criteria': [{'id': 'C1', 'question': 'The change adds a guard.'}]}
        self.output = io.StringIO()
        self.heavy = self.root / 'gates_open_heavy_run.py'
        self.heavy.write_text(GATES_OPEN % str(SCRIPTS))
        self.cli_launcher = self.root / 'verify_cli.py'
        self.cli_launcher.write_text(CLI % str(self.heavy))
        patch = mock.patch.object(verify, 'HEAVY', self.heavy)
        patch.start()
        self.addCleanup(patch.stop)

    def large_verification(self, passed, *extra):
        output = "synthetic test detail café\n" * 200
        args = ["verify_claim.py", "--brief", "fixture.json", "--base", self.base, "--head", self.head,
                "--ledger-id", self.dispatch, "--checkout", str(self.checkout), *extra]
        brief = dict(scope=["target.txt"], tests=[["synthetic"]], criteria=[])
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", args), mock.patch.object(verify, "retire"), \
                mock.patch.object(verify, "load_brief", return_value=brief), \
                mock.patch.object(verify, "receipt_covers", return_value=False), \
                mock.patch.object(verify, "run_test", return_value=(passed, output, 0 if passed else 1)), \
                mock.patch.object(verify.record, "write_verification"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = verify.main()
        return code, out.getvalue(), err.getvalue()

    def test_large_passing_verification_caps_output_without_changing_full_report(self):
        code, out, err = self.large_verification(True)
        self.assertLessEqual(len((out + err).encode()), 4096)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("PASS verification mechanics"))
        self.assertTrue(out.rstrip().endswith("use --full."))
        full_code, full, full_err = self.large_verification(True, "--full")
        self.assertEqual((full_code, full_err), (code, err))
        self.assertEqual(full.count("synthetic test detail"), 200)

    def test_large_failed_verification_keeps_all_failed_test_output(self):
        code, out, err = self.large_verification(False)
        full_code, full, full_err = self.large_verification(False, "--full")
        self.assertEqual((code, err), (full_code, full_err))
        self.assertEqual(code, 1)
        self.assertGreater(len((out + err).encode()), 4096)
        self.assertEqual(out.count("synthetic test detail"), 200)
        self.assertEqual(full.count("synthetic test detail"), 200)
        self.assertIn("FAIL test 1: exit=1", out)

    def cli(self, script, *args):
        """Run a verify_claim.py copy from the command line, its tests launched through the gates-open wrapper."""
        return subprocess.run([sys.executable, '-I', str(self.cli_launcher), str(script), *args],
                              capture_output=True, text=True)

    def git(self, *argv):
        return subprocess.run(['git', '-C', str(self.checkout), *argv], capture_output=True, text=True, check=True).stdout.strip()

    def run_verify(self, **kwargs):
        with contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(self.output):
            return verify.verify(self.brief, self.base, kwargs.get('head', self.head), self.dispatch,
                                 self.checkout, kwargs.get('source', 'host'), kwargs.get('answers', {}), timeout=kwargs.get('timeout', 5))

    def receipt(self):
        return json.loads((self.home / '.finolabs/vibecode/state/verification' / (self.dispatch + '.json')).read_text())

    def test_default_dispatch_receipt_is_accepted_and_prevents_a_repeat_unless_forced(self):
        self.dispatch = self.start()
        brief = self.root / "brief.json"
        brief.write_text(json.dumps(self.brief))
        argv = ["verify_claim.py", "--brief", str(brief), "--base", self.base, "--head", self.head,
                "--checkout", str(self.checkout)]
        env = {"PATH": os.defpath, "FNL_DISPATCH_ID": self.dispatch}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(verify, "run_test", return_value=(True, "ran\n", "0")) as run, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(verify.main(), 0)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(self.receipt()["tests"], "passed")
            out.truncate(0)
            out.seek(0)
            self.assertEqual(verify.main(), 0)
            self.assertEqual(len(out.getvalue().splitlines()), 1)
            self.assertIn("already passed", out.getvalue())
            self.assertEqual(run.call_count, 1)
            with mock.patch.object(sys, "argv", [*argv, "--again"]):
                self.assertEqual(verify.main(), 0)
            self.assertEqual(run.call_count, 2)
        accepted = self.accept(self.dispatch)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_passing_receipt_for_other_tests_does_not_skip_verification(self):
        self.dispatch = self.start()
        brief = self.root / "brief.json"
        brief.write_text(json.dumps(self.brief))
        argv = ["verify_claim.py", "--brief", str(brief), "--base", self.base, "--head", self.head,
                "--ledger-id", self.dispatch, "--checkout", str(self.checkout)]
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(verify, "run_test", return_value=(True, "ran\n", "0")) as run, \
                contextlib.redirect_stdout(out):
            self.assertEqual(verify.main(), 0)
            digest = self.receipt()["brief_digest"]
            self.brief["tests"] = [["python3", "-m", "unittest", "tests.test_other"]]
            brief.write_text(json.dumps(self.brief))
            self.assertEqual(verify.main(), 0)
            self.assertEqual(run.call_count, 2)
            self.assertNotIn("already passed", out.getvalue())
            self.assertNotEqual(self.receipt()["brief_digest"], digest)

    def test_passing_batch_modules_write_the_first_verification_receipt_without_rerunning(self):
        (self.checkout / ".git/info/exclude").write_text("__pycache__/\n")
        for name in ("test_alpha.py", "test_beta.py", "test_gamma.py"):
            (self.checkout / name).write_text("import unittest\nclass Example(unittest.TestCase):\n"
                                              "    def test_passes(self):\n        pass\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Add synthetic modules")
        self.head = self.git("rev-parse", "HEAD")
        self.dispatch = self.start()
        self.brief = {"scope": ["target.txt", "test_*.py"], "criteria": [],
                      "tests": [["python3", "-m", "unittest", "test_beta", "test_alpha"]]}
        batch = subprocess.run([sys.executable, "-I", str(self.heavy), "run", "--batch", "--jobs", "1", "--",
                                "python3", "-m", "unittest", "test_alpha", "test_beta", "test_gamma"],
                               cwd=self.checkout, env={"PATH": os.defpath}, capture_output=True, text=True)
        self.assertEqual(batch.returncode, 0, batch.stdout + batch.stderr)
        self.assertEqual(self.verify_with_receipt(), (True, False))
        self.assertIn("whole batch modules", self.output.getvalue())
        self.assertEqual(self.receipt()["tests"], "passed")
        accepted = self.accept(self.dispatch)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_shared_sandbox_reuses_batch_passes_and_reports_storage_failure(self):
        import heavy_run as heavy
        import data_root as dr

        self.checkout.joinpath(".git/info/exclude").write_text("__pycache__/\n")
        for name in ("test_sandbox_alpha", "test_sandbox_beta"):
            self.checkout.joinpath(name + ".py").write_text(
                "import unittest\nclass Example(unittest.TestCase):\n    def test_passes(self):\n        pass\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Add synthetic sandbox modules")
        self.head = self.git("rev-parse", "HEAD")
        self.dispatch = self.start()
        run = self.root.resolve() / "fnl-run-0123456789abcdef"
        run.mkdir(mode=0o700)
        env = {"PATH": os.defpath, "TMPDIR": str(run), "FNL_RUN_ROLE": "worker",
               "FNL_DISPATCH_ID": self.dispatch, "FNL_SHARED_SANDBOX_RUN": "synthetic"}
        folder = dr.data_folder

        def sandbox_folder(relative=".", **kwargs):
            if kwargs.get("create") and relative == "state/test-passes":
                raise PermissionError("synthetic sandbox denial")
            return folder(relative, **kwargs)

        self.brief = {"scope": ["target.txt", "test_sandbox_*.py"], "criteria": [],
                      "tests": [["python3", "-m", "unittest", "test_sandbox_beta", "test_sandbox_alpha"]]}
        brief_file = self.root / "brief.json"
        brief_file.write_text(json.dumps(self.brief))
        argv = ["verify_claim.py", "--brief", str(brief_file), "--base", self.base, "--head", self.head,
                "--ledger-id", self.dispatch, "--checkout", str(self.checkout)]
        command = [sys.executable, "-m", "unittest", "test_sandbox_alpha"]
        stderr = io.StringIO()
        launch = lambda options: [sys.executable, "-I", str(self.heavy), *options]
        here = os.getcwd()
        os.chdir(self.checkout)
        self.addCleanup(os.chdir, here)
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(dr, "data_folder", sandbox_folder), \
                mock.patch.object(heavy, "memory_gates_available", return_value=False), \
                mock.patch.object(heavy, "read_load", return_value=1.0), \
                mock.patch.object(heavy, "read_free_gb", return_value=8.0), \
                mock.patch.object(heavy, "share_launch", launch), \
                contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(stderr):
            self.assertEqual(heavy.main(["run", "--batch", "--jobs", "2", "--",
                                        "python3", "-m", "unittest", "test_sandbox_alpha", "test_sandbox_beta"]), 0)
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(verify, "run_test", side_effect=AssertionError("test ran again")):
                self.assertEqual(verify.main(), 0)
            self.assertIn("whole batch modules", self.output.getvalue())
            self.assertEqual(self.receipt()["tests"], "passed")
            self.assertEqual(heavy.main(["run", "--", *command]), 76)
            self.assertEqual((run / "test-passes").stat().st_mode & 0o777, 0o700)
            self.assertFalse((self.home / ".finolabs/vibecode/state/test-passes").exists())

            run.chmod(0o755)
            # Capture the child's descriptor writes so its unittest summary stays out of the parent suite's stderr.
            rerun = subprocess.run([sys.executable, "-I", str(self.heavy), "run", "--", *command],
                                   env=env, capture_output=True)
            self.assertEqual(rerun.returncode, 0, rerun.stderr)
            self.assertEqual(heavy.test_counts(rerun.stderr), (1, 0, 0))
            self.assertEqual(rerun.stderr.count(b"heavy_run: could not keep the test pass record\n"), 1)

    def test_shared_sandbox_refuses_large_unittest_groups_before_any_test_runs(self):
        self.brief["tests"].append(["python3", "-m", "unittest", "test_alpha", "test_beta", "test_gamma"])
        path = self.root / "brief.json"
        path.write_text(json.dumps(self.brief))
        argv = ["verify_claim.py", "--brief", str(path), "--base", self.base, "--head", self.head,
                "--checkout", str(self.checkout)]
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"FNL_SHARED_SANDBOX_RUN": ""}, clear=True), \
                mock.patch.object(sys, "argv", argv), mock.patch.object(verify, "run_test") as run, \
                contextlib.redirect_stderr(err):
            self.assertEqual(verify.main(), 2)
        run.assert_not_called()
        self.assertIn("memory pressure cannot be read here. Run at most two unittest modules per command.",
                      err.getvalue())
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(verify.load_brief(path), self.brief)

    def test_verifier_passes_sandbox_presence_to_wrapper(self):
        with mock.patch.dict(os.environ, {"PATH": os.defpath, "FNL_SHARED_SANDBOX_RUN": "synthetic"}, clear=True), \
                mock.patch.object(verify.subprocess, "Popen", side_effect=RuntimeError("captured")) as launch:
            with self.assertRaisesRegex(RuntimeError, "captured"):
                verify.run_test([sys.executable, "-c", "pass"], self.checkout, 5)
        self.assertIn("FNL_SHARED_SANDBOX_RUN", launch.call_args.kwargs["env"])

    def test_shared_sandbox_rejects_unsafe_run_folders(self):
        import record

        state = record.pass_checkout(self.checkout)
        key = record.pass_key(state, ["python3", "-m", "unittest", "test_sandbox"])
        real = self.root.resolve() / "fnl-run-0123456789abcdef"
        real.mkdir(mode=0o700)
        link = real.with_name("fnl-run-fedcba9876543210")
        link.symlink_to(real, target_is_directory=True)
        env = {"TMPDIR": str(real), "FNL_RUN_ROLE": "worker", "FNL_DISPATCH_ID": self.dispatch,
               "FNL_SHARED_SANDBOX_RUN": "synthetic"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(record.keep_passes({key: int(time.time())}))
            self.assertIn(key, record.recorded_passes())
            with mock.patch.dict(os.environ, {"TMPDIR": str(link)}):
                self.assertEqual(record.recorded_passes(), {})
                self.assertFalse(record.keep_passes({key: int(time.time())}))
            with mock.patch.object(os, "getuid", return_value=real.stat().st_uid + 1):
                self.assertEqual(record.recorded_passes(), {})
                self.assertFalse(record.keep_passes({key: int(time.time())}))
            real.chmod(0o755)
            self.assertEqual(record.recorded_passes(), {})
            self.assertFalse(record.keep_passes({key: int(time.time())}))

    def test_reuses_arbitrary_command_without_dispatch(self):
        with mock.patch.dict(os.environ, {'PATH': os.defpath}, clear=True):
            passed, _, _ = verify.run_test(self.brief['tests'][0], self.checkout, 5)
            self.assertTrue(passed)
            self.dispatch = None
            with mock.patch.object(verify, 'run_test', side_effect=AssertionError('test ran again')):
                passed, _ = self.run_verify()
        self.assertTrue(passed)
        self.assertIn('PASS test 1: exit=0 pass record', self.output.getvalue())

    def test_pass_runs_exact_commands_and_stores_only_metadata(self):
        passed, requests = self.run_verify()
        self.assertTrue(passed)
        self.assertIn('one test passed', self.output.getvalue())
        receipt = self.receipt()
        self.assertEqual(receipt['tests'], 'passed')
        self.assertEqual(receipt['mechanical'], 'passed')
        self.assertEqual(receipt['head'], self.head)
        self.assertNotIn('guard', json.dumps(receipt))
        self.assertNotIn(str(self.checkout), json.dumps(receipt))
        self.assertEqual(receipt['criteria'][0]['answer'], 'insufficient')
        path = self.home / '.finolabs/vibecode/state/verification' / (self.dispatch + '.json')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        packet = requests['C1']
        answer = {k: packet[k] for k in ('question', 'evidence_sha256')}
        answer.update(answer='yes', quote='one test passed')
        with contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(self.output):
            self.assertTrue(verify.complete_host(requests, {'C1': answer}, self.dispatch, self.head, self.checkout))
        self.assertEqual(self.receipt()['criteria'][0]['answer'], 'yes')

    def heavy_receipt(self, *runs, dispatch=None, writer=None):
        """A test receipt as heavy_run.py writes it, through the shared writer, plus an open ledger start."""
        import record
        dispatch = dispatch or self.dispatch
        for run in runs:
            record.append_test_run(dispatch, {'head': self.head, 'checkout_id': record.checkout_identity(self.checkout),
                                              'at_top': True, 'extra_env': False,
                                              'clean_before': True, 'clean_after': True,
                                              'modules': ['tests.test_a'], 'exit': 0, 'passed': 3, 'failed': 0,
                                              'skipped': 0, 'time': 1765274100, **run})
        if writer:
            path = self.home / '.finolabs/vibecode/state/test-receipts' / (dispatch + '.json')
            path.write_text(path.read_text().replace('"heavy_run"', json.dumps(writer)))
        self.ledger_records({'event': 'start', 'id': self.dispatch, 'agent': 'codex'})

    def ledger_records(self, *records):
        path = self.home / '.finolabs/vibecode/ledger.jsonl'
        path.write_text(''.join(json.dumps(r) + '\n' for r in records))
        path.chmod(0o600)

    def verify_with_receipt(self):
        with mock.patch.object(verify, 'run_test', return_value=(True, 'ran\n', '0')) as rerun:
            passed, _ = self.run_verify()
        return passed, rerun.called

    def test_a_matching_passing_test_receipt_replaces_the_rerun(self):
        # docs/specs/worker-mode.md A4: nothing reruns, and the normal verification receipt is written.
        self.brief['tests'] = [['python3', '-m', 'unittest', 'tests.test_a'],
                               ['python3', '-m', 'unittest', 'tests.test_b']]
        self.heavy_receipt({}, {'modules': ['tests.test_b', 'tests.test_c']})
        self.assertEqual(self.verify_with_receipt(), (True, False))
        self.assertIn('PASS test 2: exit=0 receipt', self.output.getvalue())
        self.assertEqual((self.receipt()['tests'], self.receipt()['mechanical']), ('passed', 'passed'))

    def test_a_receipt_of_another_dispatch_is_never_carried_forward(self):
        # A misplaced receipt naming another dispatch starts a fresh one on the next append (worker-mode.md A4).
        import record
        other = 'd20261107-000000-ffff'
        self.heavy_receipt({}, dispatch=other)
        folder = self.home / '.finolabs/vibecode/state/test-receipts'
        target = folder / (self.dispatch + '.json')
        target.write_bytes((folder / (other + '.json')).read_bytes())
        target.chmod(0o600)
        self.heavy_receipt({'modules': ['tests.test_b']})
        runs = record.read_test_receipt(self.dispatch)['runs']
        self.assertEqual([run['modules'] for run in runs], [['tests.test_b']])

    def test_any_failed_receipt_condition_reruns_the_tests(self):
        self.brief['tests'] = [['python3', '-m', 'unittest', 'tests.test_a']]
        other = 'd20261107-000000-ffff'
        start = {'event': 'start', 'id': self.dispatch, 'agent': 'codex'}
        for name, prepare in [
            ('moved head', lambda: self.heavy_receipt({'head': self.base})),
            ('dirty tree', lambda: (self.heavy_receipt({}), (self.checkout / 'new.txt').write_text('x'))),
            ('dirty run', lambda: self.heavy_receipt({'clean_after': False})),
            ('failed run', lambda: self.heavy_receipt({'exit': 1, 'failed': 1})),
            ('later failed run', lambda: self.heavy_receipt({}, {'exit': 1, 'failed': 1})),
            ('missing module', lambda: self.heavy_receipt({'modules': ['tests.test_b']})),
            ('wrong dispatch', lambda: self.heavy_receipt({}, dispatch=other)),
            ('no open start', lambda: (self.heavy_receipt({}), self.ledger_records(start, {'event': 'finish', 'id': self.dispatch}))),
            ('no start', lambda: (self.heavy_receipt({}), self.ledger_records({'event': 'start', 'id': other}))),
            ('other writer', lambda: self.heavy_receipt({}, writer='verify_claim')),
            ('unreadable command', lambda: (self.heavy_receipt({}), self.brief.update(
                tests=[['python3', '-m', 'unittest', '-v', 'tests.test_a']]))),
            # Review round 1 of pull request 535: only a full pass of the exact recorded form in this checkout counts.
            ('all skipped', lambda: self.heavy_receipt({'passed': 0, 'skipped': 3})),
            ('some skipped', lambda: self.heavy_receipt({'passed': 2, 'skipped': 1})),
            ('no test ran', lambda: self.heavy_receipt({'passed': 0})),
            ('later unparsed run', lambda: self.heavy_receipt({}, {'exit': 1, 'passed': 0, 'failed': 1})),
            # Final round B1 of pull request 551: a later zero-exit run that skipped or ran nothing hides a pass.
            ('later zero-exit skip', lambda: self.heavy_receipt({}, {'passed': 2, 'skipped': 1})),
            ('later zero-exit empty run', lambda: self.heavy_receipt({}, {'passed': 0})),
            ('other checkout', lambda: self.heavy_receipt({'checkout_id': 'f' * 64})),
            # Review round 2 of pull request 535: only an invocation at the top level with the base environment.
            ('nested folder', lambda: self.heavy_receipt({'at_top': False})),
            ('extra environment', lambda: self.heavy_receipt({'extra_env': True})),
            ('isolated command', lambda: (self.heavy_receipt({}), self.brief.update(
                tests=[['python3', '-I', '-m', 'unittest', 'tests.test_a']]))),
            ('other interpreter', lambda: (self.heavy_receipt({}), self.brief.update(
                tests=[['/opt/synthetic/bin/python3', '-m', 'unittest', 'tests.test_a']]))),
            ('versioned interpreter', lambda: (self.heavy_receipt({}), self.brief.update(
                tests=[['python3.12', '-m', 'unittest', 'tests.test_a']]))),
        ]:
            with self.subTest(name):
                for folder in ('state/test-receipts', 'state/verification'):
                    target = self.home / '.finolabs/vibecode' / folder
                    for item in target.glob('*.json') if target.exists() else ():
                        item.unlink()
                (self.checkout / 'new.txt').unlink(missing_ok=True)
                self.brief['tests'] = [['python3', '-m', 'unittest', 'tests.test_a']]
                prepare()
                self.assertTrue(self.verify_with_receipt()[1])
                self.assertNotIn('exit=0 receipt', self.output.getvalue())

    def test_a_retired_jev_source_is_judged_by_the_host_with_no_fallback(self):
        self.run_verify(source='jev')
        self.assertFalse(self.receipt()['criteria'][0]['fallback'])
        self.assertEqual(self.receipt()['criteria'][0]['source'], 'host')
        self.assertNotIn('Jev', self.output.getvalue())

    def test_scope_dirty_checkout_and_failed_tests_cannot_pass(self):
        self.brief['scope'] = ['other.txt']
        passed, _ = self.run_verify()
        self.assertFalse(passed)
        self.assertEqual(self.receipt()['mechanical'], 'failed')
        self.brief['scope'] = ['target.txt']
        (self.checkout / 'untracked.txt').write_text('not committed')
        (self.checkout / 'rendered.txt').write_text('generated')
        (self.checkout / 'target.txt').write_text('edited\n')
        passed, _ = self.run_verify()
        self.assertFalse(passed)
        for label in ('clean checkout', 'final checkout'):
            self.assertIn(f'FAIL {label}: tracked files modified: 1, untracked files: 2; commit them, or write generated '
                          'files to a git-ignored folder\n', self.output.getvalue())
        self.assertNotIn('rendered.txt', self.output.getvalue())
        self.git('checkout', '-q', 'target.txt')
        (self.checkout / 'rendered.txt').unlink()
        (self.checkout / 'untracked.txt').unlink()
        self.brief['tests'] = [[sys.executable, '-c', 'raise SystemExit(1)']]
        passed, _ = self.run_verify()
        self.assertFalse(passed)
        self.assertEqual(self.receipt()['tests'], 'failed')

    def test_stale_head_refuses_receipt_and_test_mutation_fails(self):
        with self.assertRaises(ValueError):
            self.run_verify(head=self.base)
        self.brief['tests'] = [[sys.executable, '-c', 'open("target.txt","w").write("changed")']]
        passed, _ = self.run_verify()
        self.assertFalse(passed)
        self.assertIn('FAIL final checkout', self.output.getvalue())

    def test_documents_are_asked_separately_and_compared_in_code(self):
        self.brief['criteria'] = [{'id': 'C1', 'documents': [
            {'path': 'target.txt', 'question': 'The document says the guard was added.'},
            {'path': 'target.txt', 'question': 'The document says the guard was added.'}]}]
        answers = [dict(id='C1.1', answer='yes', source='host', fallback=False),
                   dict(id='C1.2', answer='no', source='host', fallback=False)]
        with mock.patch.object(verify, 'ask', side_effect=answers) as ask:
            self.run_verify()
        self.assertEqual(ask.call_count, 2)
        self.assertEqual(ask.call_args_list[0].args[1], 'added guard')
        self.assertEqual(self.receipt()['criteria'][-1]['answer'], 'no')

    def test_timeout_output_limit_and_no_extra_command(self):
        # heavy_run.py stops a test at its maximum run time (exit 124); verify_claim stops one past the output cap.
        for code, expected in [('import time; time.sleep(5)', '124'), ('print("a"*70000)', 'limit')]:
            with self.subTest(code=code):
                passed, _, reason = verify.run_test([sys.executable, '-c', code], self.checkout, .2)
                self.assertFalse(passed)
                self.assertEqual(reason, expected)
        marker = self.root / 'marker'
        passed, _, _ = verify.run_test([sys.executable, '-c', 'import sys; print(sys.argv[1])', f'; touch {marker}'], self.checkout, 5)
        self.assertTrue(passed)
        self.assertFalse(marker.exists())

    # The delegate's one run is the acceptance evidence (docs/specs/release-0.4.0.md, F2)

    def test_each_copy_launches_its_tests_through_the_sibling_heavy_run(self):
        for script in (SCRIPTS / 'verify_claim.py', ROOT / 'skills/verify/scripts/verify_claim.py'):
            with self.subTest(script=script):
                fresh_spec = importlib.util.spec_from_file_location('fresh_verify', script)
                fresh = importlib.util.module_from_spec(fresh_spec)
                fresh_spec.loader.exec_module(fresh)
                self.assertEqual(fresh.HEAVY, script.parent / 'heavy_run.py')
                self.assertTrue(fresh.HEAVY.is_file())

    def ledger(self, *args):
        return subprocess.run([sys.executable, '-I', str(LEDGER), *args], capture_output=True, text=True,
                              env={'PATH': os.defpath, 'FNL_WORKTREE_CLEAN': 'manual'})

    def start(self, checkout=None):
        done = self.ledger('start', '--project', 'demo', '--task', 'add guard', '--kind', 'implement', '--grade',
                           'medium', '--agent', 'codex', '--model', 'm1', '--budget', '40', '--level', '2',
                           '--checkout', str(checkout or self.checkout))
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def accept(self, ident, checkout=None):
        return self.ledger('finish', ident, '--outcome', 'accepted', '--checkout', str(checkout or self.checkout))

    def test_a_brief_test_naming_heavy_run_is_refused_and_never_launched(self):
        # The verifier adds the heavy-job lock itself; it never strips a wrapper whose program or options it cannot
        # vouch for, so a brief lists the bare command.
        launched = self.root / 'launched'
        tail = ['--', sys.executable, '-c', 'open(%r, "w").write("ran")' % str(launched)]
        for argv in ([sys.executable, '-I', str(SCRIPTS / 'heavy_run.py'), 'run'] + tail,
                     ['python3', '-I', 'scripts/heavy_run.py', 'run', '--label', 'x', '--pass-env', 'NAME'] + tail,
                     [str(SCRIPTS / 'heavy_run.py'), 'run'] + tail,
                     ['env', 'python3', str(self.root / 'heavy_run.py'), 'run', '--secret-option'] + tail):
            with self.subTest(argv=argv[:3]):
                self.output = io.StringIO()
                self.brief['tests'] = [argv]
                passed, _ = self.run_verify()
                self.assertFalse(passed)
                self.assertEqual(self.receipt()['tests'], 'failed')
                self.assertIn('Test names heavy_run.py; list the bare command; refused', self.output.getvalue())
                self.assertNotIn('--secret-option', self.output.getvalue())
                self.assertFalse(launched.exists())

    def test_a_lock_wait_cap_prints_wait_and_records_not_run_unless_a_test_failed(self):
        stub = self.root / 'waiting_heavy_run.py'
        stub.write_text('import subprocess, sys\ncommand = sys.argv[sys.argv.index("--") + 1:]\n'
                        'if command[-1] == "WAIT":\n'
                        '    print("no test ran: another heavy job holds the lock", file=sys.stderr)\n    sys.exit(75)\n'
                        'sys.exit(subprocess.call(command))\n')
        waiting = [sys.executable, '-c', 'pass', 'WAIT']
        with mock.patch.object(verify, 'HEAVY', stub):
            self.brief['tests'] = [waiting, [sys.executable, '-c', 'pass']]
            passed, _ = self.run_verify()
            self.assertFalse(passed)
            self.assertIn('WAIT test 1: no test ran (heavy-job lock wait cap)', self.output.getvalue())
            self.assertNotIn('FAIL test 1', self.output.getvalue())
            self.assertIn('verify_claim: no test ran while waiting for the heavy-job lock; no pass was written. ' + NEXT_STEP,
                          self.output.getvalue())
            self.assertEqual(self.receipt()['tests'], 'not-run')
            self.assertEqual(self.receipt()['mechanical'], 'failed')
            self.brief['tests'] = [waiting, [sys.executable, '-c', 'raise SystemExit(1)']]
            self.run_verify()
            self.assertEqual(self.receipt()['tests'], 'failed')

    def limited(self, gates, total=2.0):
        """Verify through the real heavy_run.py with `gates` patched into it, its own wait cap far past `total`."""
        wrapper = self.root / 'gated_heavy_run.py'
        wrapper.write_text((GATES_OPEN % str(SCRIPTS)).replace(
            'sys.exit(h.main())', 'limits = h.limits\nh.limits = lambda: dict(limits(), wait_minutes=.2)\n'
            + gates + '\nsys.exit(h.main())'))
        self.output = io.StringIO()
        start = time.monotonic()
        with mock.patch.object(verify, 'HEAVY', wrapper), mock.patch.object(verify, 'TOTAL', total, create=True), \
                mock.patch.object(verify, 'HEAVY_GRACE', .3), mock.patch.object(verify, 'GRACE', .3):
            passed, _ = self.run_verify(timeout=60)
        return passed, self.output.getvalue(), time.monotonic() - start

    def test_a_wait_that_uses_up_the_total_time_stops_names_its_cause_and_writes_no_pass(self):
        ran = self.root / 'ran'
        command = [sys.executable, '-c', f'open({str(ran)!r}, "w")']
        self.brief['tests'] = [command, [*command, 'second']]
        for gates, cause in (('h.read_load = lambda: 999.0', 'load'),
                             ('h.memory_gates_available = lambda: True; h.read_free_gb = lambda: 0.1; '
                              'h.read_pressure = lambda: "normal"; h.read_swapout_bytes = lambda: 0', 'memory'),
                             ('h.take_slot = h.take_heavy = lambda *_: ("another heavy job holds the lock", "lock", None)',
                              'the heavy-job lock')):
            with self.subTest(cause=cause):
                passed, output, elapsed = self.limited(gates)
                self.assertFalse(passed)
                self.assertLess(elapsed, 6)
                self.assertIn(f'verify_claim: stopped at its time limit while waiting for {cause}; no pass was written. '
                              + NEXT_STEP + '\n', output)
                self.assertEqual(output.count('stopped at its time limit'), 1)
                self.assertIn('WAIT test 2: no test ran (time limit)', output)
                self.assertNotIn('FAIL test', output)
                self.assertFalse(ran.exists())
                self.assertEqual((self.receipt()['tests'], self.receipt()['mechanical']), ('not-run', 'failed'))

    def test_a_wait_names_how_long_the_holder_ran_and_whose_it_is_but_never_its_name(self):
        # The holder's label and repository name come from another project, so the answer leaves them out.
        for same, whose in ((True, 'this repository'), (False, 'another repository')):
            with self.subTest(whose=whose):
                gates = ('import time\nown = h.repository()[0]\n'
                         'h.heavy_holder = lambda: {"label": "secret suite", "repo": %s, "repo_name": "secret-repo", '
                         '"started": int(time.time()) - 3960}\n'
                         'h.take_slot = h.take_heavy = lambda *_: ("light run beside a heavy job: needs 12.0 GB free memory '
                         '(11.0 GB free)", "memory", None)' % ('own' if same else '"other"'))
                self.brief['tests'] = [[sys.executable, '-c', 'pass']]
                passed, output, _ = self.limited(gates)
                self.assertFalse(passed)
                self.assertIn('no test ran: light run beside a heavy job: needs 12.0 GB free memory (11.0 GB free)\n', output)
                self.assertIn(f'; the job that holds the heavy-job lock has run 66 min and belongs to {whose}; no pass was '
                              'written. ' + NEXT_STEP, output)
                self.assertNotIn('secret', output)

    def test_a_test_cut_by_the_total_time_is_unfinished_and_the_next_run_reuses_the_passed_ones(self):
        slow = self.root / 'slow'
        slow.write_text('')
        code = f'import os, time; time.sleep(20 if os.path.exists({str(slow)!r}) else 0)'
        self.brief['tests'] = [[sys.executable, '-c', 'pass'], [sys.executable, '-c', code]]
        passed, output, elapsed = self.limited('', total=4.0)
        self.assertFalse(passed)
        self.assertLess(elapsed, 8)
        self.assertIn('WAIT test 2: the test did not finish (time limit)', output)
        self.assertIn('stopped at its time limit while the tests were running; no pass was written.', output)
        self.assertNotIn('FAIL test', output)
        self.assertEqual(self.receipt()['tests'], 'not-run')
        slow.unlink()
        passed, output, _ = self.limited('', total=10.0)
        self.assertTrue(passed, output)
        self.assertIn('PASS test 1: exit=0 pass record', output)

    def test_a_pause_prints_wait_and_records_not_run(self):
        stub = self.root / 'paused_heavy_run.py'
        stub.write_text('import sys\nprint("heavy_run: paused", file=sys.stderr)\nsys.exit(77)\n')
        with mock.patch.object(verify, 'HEAVY', stub):
            self.brief['tests'] = [[sys.executable, '-c', 'pass']]
            passed, _ = self.run_verify()
        self.assertFalse(passed)
        self.assertIn('WAIT test 1: no test ran (a pause is active)', self.output.getvalue())
        self.assertIn('verify_claim: no test ran (a pause is active); no pass was written. ' + NEXT_STEP,
                      self.output.getvalue())
        self.assertNotIn('FAIL test 1', self.output.getvalue())
        self.assertEqual(self.receipt()['tests'], 'not-run')

    def test_a_test_that_itself_uses_a_reserved_exit_fails_and_is_never_a_wait(self):
        # heavy_run.py reports a command's own reserved exit as 1.
        for code in ('raise SystemExit(75)', 'import sys; print("no test ran"); sys.exit(75)',
                     'raise SystemExit(76)', 'raise SystemExit(77)'):
            with self.subTest(code=code):
                self.output = io.StringIO()
                self.brief['tests'] = [[sys.executable, '-c', code]]
                passed, _ = self.run_verify()
                self.assertFalse(passed)
                self.assertIn('FAIL test 1: exit=1', self.output.getvalue())
                self.assertNotIn('WAIT', self.output.getvalue())
                self.assertEqual(self.receipt()['tests'], 'failed')

    def timed_run(self, code):
        start = time.monotonic()
        with mock.patch.object(verify, 'GRACE', .3):
            result = verify.run_test([sys.executable, '-c', code], self.checkout, 5)
        return result, time.monotonic() - start

    def test_a_test_ignoring_term_past_the_output_cap_ends_under_its_wrapper(self):
        # heavy_run.py forwards the TERM and stays the test's supervisor: the verifier waits for it, not past it.
        code = ('import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
                'sys.stdout.write("a" * 70000)\nsys.stdout.flush()\ntime.sleep(1)\n')
        (passed, _, reason), elapsed = self.timed_run(code)
        self.assertFalse(passed)
        self.assertEqual(reason, 'limit')
        self.assertLess(elapsed, 5)

    def fake_wrapper(self, body):
        """A stand-in for heavy_run.py: `body` runs with `command` (the test argv) and `deadline` (its seconds)."""
        wrapper = self.root / 'fake_heavy_run.py'
        wrapper.write_text('import os, signal, subprocess, sys, time\n'
                           'command = sys.argv[sys.argv.index("--") + 1:]\n'
                           'deadline = float(sys.argv[sys.argv.index("--max-minutes") + 1]) * 60\n' + body)
        return mock.patch.object(verify, 'HEAVY', wrapper)

    def test_past_the_output_cap_the_verifier_leaves_the_wrapper_its_deadline(self):
        # The test ignores TERM; only its supervisor's deadline stops it. Killing the supervisor first would orphan it.
        done = self.root / 'supervised'
        body = ('child = subprocess.Popen(command, start_new_session=True)\n'
                'signal.signal(signal.SIGTERM, lambda number, _: os.killpg(child.pid, number))\n'
                'limit = time.monotonic() + deadline\n'
                'while child.poll() is None and time.monotonic() < limit:\n    time.sleep(0.02)\n'
                'if child.poll() is None:\n    os.killpg(child.pid, signal.SIGKILL)\n    child.wait()\n'
                'open(%r, "w").write(str(child.pid))\nsys.exit(124)\n' % str(done))
        test = ('import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
                'sys.stdout.write("a" * 70000)\nsys.stdout.flush()\ntime.sleep(30)\n')
        start = time.monotonic()
        with self.fake_wrapper(body), mock.patch.object(verify, 'GRACE', .3), \
                mock.patch.object(verify, 'HEAVY_GRACE', 1):
            passed, _, reason = verify.run_test([sys.executable, '-c', test], self.checkout, 1.5)
        elapsed = time.monotonic() - start
        self.assertEqual((passed, reason), (False, 'limit'))
        self.assertTrue(done.exists(), 'the verifier returned before the wrapper ended the test')
        with self.assertRaises(ProcessLookupError):
            os.kill(int(done.read_text()), 0)
        self.assertGreaterEqual(elapsed, 1.2)  # it waited for the wrapper's deadline
        self.assertLess(elapsed, 1.5 + 1 + .3 + 2)

    def test_an_early_overflow_sends_no_signal_that_could_end_the_wrapper_before_its_handler(self):
        # The wrapper has no TERM handler yet: a TERM would end it and orphan the test. The verifier sends none.
        done = self.root / 'supervised'
        body = ('child = subprocess.Popen(command, start_new_session=True)\nchild.wait()\n'
                'open(%r, "w").write("ended")\nsys.exit(child.returncode)\n' % str(done))
        test = 'import sys, time\nsys.stdout.write("a" * 70000)\nsys.stdout.flush()\ntime.sleep(.5)\n'
        with self.fake_wrapper(body), mock.patch.object(verify, 'GRACE', .3):
            passed, _, reason = verify.run_test([sys.executable, '-c', test], self.checkout, 5)
        self.assertEqual((passed, reason), (False, 'limit'))
        self.assertEqual(done.read_text(), 'ended')

    def test_a_wrapper_outliving_its_own_deadline_handling_is_killed_within_the_bound(self):
        body = ('signal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
                'sys.stdout.write("a" * 70000)\nsys.stdout.flush()\ntime.sleep(60)\n')
        start = time.monotonic()
        with self.fake_wrapper(body), mock.patch.object(verify, 'GRACE', .3), \
                mock.patch.object(verify, 'HEAVY_GRACE', .5):
            passed, _, reason = verify.run_test([sys.executable, '-c', 'pass'], self.checkout, .5)
        elapsed = time.monotonic() - start
        self.assertEqual((passed, reason), (False, 'limit'))
        self.assertGreaterEqual(elapsed, .5 + .5 + .3)
        self.assertLess(elapsed, 4)

    def test_a_descendant_holding_the_pipe_does_not_hang_the_verifier(self):
        code = ('import subprocess, sys\nsubprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"],'
                ' start_new_session=True)\nprint("parent done")\n')
        (passed, output, reason), elapsed = self.timed_run(code)
        self.assertTrue(passed, output)
        self.assertEqual(reason, '0')
        self.assertIn('parent done', output)
        self.assertLess(elapsed, 2.5)

    def test_a_refused_replacement_brief_leaves_no_earlier_receipt(self):
        self.dispatch = self.start()
        passed, _ = self.run_verify()
        self.assertTrue(passed, self.output.getvalue())
        self.assertEqual(self.receipt()['tests'], 'passed')
        brief = self.root / 'brief.json'
        brief.write_text(json.dumps({**self.brief, 'tests': [['sh', '-c', 'true']]}))
        done = self.cli(SCRIPTS / 'verify_claim.py', '--brief', str(brief), '--base', self.base, '--head', self.head,
                        '--ledger-id', self.dispatch, '--checkout', str(self.checkout))
        self.assertEqual(done.returncode, 2)
        self.assertFalse((self.home / '.finolabs/vibecode/state/verification' / (self.dispatch + '.json')).exists())
        self.assertNotEqual(self.accept(self.dispatch).returncode, 0)

    def test_one_delegate_run_launches_each_brief_test_under_the_lock_and_the_ledger_accepts_it(self):
        held, log = self.root / 'held.py', self.root / 'launches.log'
        held.write_text(HELD % str(SCRIPTS))
        self.brief['tests'] = [[sys.executable, '-I', str(held), str(log), label]
                               for label in ('verify test 1', 'verify test 2')]
        launches = lambda: log.read_text().splitlines() if log.exists() else []
        self.dispatch = self.start()
        self.assertNotEqual(self.accept(self.dispatch).returncode, 0)  # no receipt yet
        passed, _ = self.run_verify()
        self.assertTrue(passed, self.output.getvalue())
        self.assertEqual(launches(), ['verify test 1 True', 'verify test 2 True'])  # one launch each, lock held
        receipt = self.receipt()
        other = self.start()
        stored = self.home / '.finolabs/vibecode/state/verification'
        (stored / (other + '.json')).write_bytes((stored / (self.dispatch + '.json')).read_bytes())
        os.chmod(stored / (other + '.json'), 0o600)
        self.assertNotEqual(self.accept(other).returncode, 0)  # a receipt of another dispatch
        tree = self.root / 'linked'
        self.git('worktree', 'add', '-q', '--detach', str(tree), self.head)
        self.assertNotEqual(self.accept(self.dispatch, tree).returncode, 0)  # another checkout at the same head
        (self.checkout / 'target.txt').write_text('edited after the run\n')
        self.assertNotEqual(self.accept(self.dispatch).returncode, 0)  # the checkout changed since the run
        self.git('commit', '-qam', 'Edit after the run')
        self.assertNotEqual(self.accept(self.dispatch).returncode, 0)  # the receipt names an older head
        self.git('reset', '-q', '--hard', self.head)
        self.assertEqual(self.receipt(), receipt)
        done = self.accept(self.dispatch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(launches()), 2)  # acceptance launched no test

    def test_test_process_receives_only_allowlisted_environment(self):
        injected = {'TYPESAFE_API_KEY': 'synthetic-key', 'GIT_DIR': '/' + 'synthetic/git',
                    'GIT_WORK_TREE': '/' + 'synthetic/tree', 'GIT_CONFIG_COUNT': '1',
                    'HOME': str(self.home), 'AWS_SECRET_ACCESS_KEY': 'synthetic-secret',
                    'VERIFY_TEST_MARKER': 'must-not-inherit', 'PATH': os.defpath,
                    'LANG': 'C', 'TMPDIR': str(self.root)}
        code = ('import os; '
                'assert set(os.environ) <= {"PATH", "HOME", "LANG", "TMPDIR", "FNL_DISPATCH_ID", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}, "unexpected child key"')
        with mock.patch.dict(os.environ, injected, clear=True):
            passed, output, reason = verify.run_test([sys.executable, '-c', code], self.checkout, 5)
        self.assertTrue(passed, (output, reason))

    def test_record_git_receives_only_allowlisted_environment(self):
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        executable = bin_dir / 'git'
        executable.write_text(f'#!{sys.executable}\nimport json, os\n'
                              'print(json.dumps(sorted(os.environ)))\n')
        executable.chmod(0o700)
        injected = {'PATH': str(bin_dir), 'LANG': 'C', 'TMPDIR': str(self.root),
                    'HOME': str(self.home), 'TYPESAFE_API_KEY': 'synthetic-key',
                    'AWS_SECRET_ACCESS_KEY': 'synthetic-secret', 'GIT_CONFIG_COUNT': '1',
                    'VERIFY_TEST_MARKER': 'must-not-inherit'}
        with mock.patch.dict(os.environ, injected, clear=True):
            child_keys = set(json.loads(verify.record.git(self.checkout, 'status')))
        self.assertLessEqual(child_keys, {'PATH', 'LANG', 'TMPDIR', 'LC_CTYPE', '__CF_USER_TEXT_ENCODING'})
        self.assertGreaterEqual(child_keys, {'PATH', 'LANG', 'TMPDIR'})

    def test_configured_fsmonitor_never_runs_before_or_after_tests(self):
        marker = self.root / 'fsmonitor-ran'
        monitor = self.root / 'fsmonitor'
        monitor.write_text(f'#!{sys.executable}\nimport os\nfrom pathlib import Path\n'
                           f'Path({str(marker)!r}).touch()\n')
        monitor.chmod(0o700)
        for configured_by_test in (False, True):
            with self.subTest(configured_by_test=configured_by_test):
                marker.unlink(missing_ok=True)
                if configured_by_test:
                    self.git('config', '--unset', 'core.fsmonitor')
                    code = ('import subprocess; '
                            f'subprocess.run(["git", "config", "core.fsmonitor", {str(monitor)!r}], check=True)')
                    self.brief['tests'] = [[sys.executable, '-c', code]]
                else:
                    self.git('config', 'core.fsmonitor', str(monitor))
                with mock.patch.dict(os.environ, {'TYPESAFE_API_KEY': 'synthetic-key',
                                                 'PATH': os.defpath, 'TMPDIR': str(self.root)}, clear=True):
                    passed, _ = self.run_verify()
                self.assertTrue(passed, self.output.getvalue())
                self.assertFalse(marker.exists(), 'fsmonitor executed with coordinator environment')
                self.assertEqual(self.receipt()['mechanical'], 'passed')

    def test_record_git_disables_checkout_hooks(self):
        marker = self.root / 'hook-ran'
        hooks = self.root / 'hooks'
        hooks.mkdir()
        hook = hooks / 'pre-commit'
        hook.write_text(f'#!{sys.executable}\nfrom pathlib import Path\n'
                        f'Path({str(marker)!r}).touch()\n')
        hook.chmod(0o700)
        self.git('config', 'core.hooksPath', str(hooks))
        verify.record.git(self.checkout, 'commit', '--allow-empty', '-qm', 'Check disabled hooks')
        self.assertFalse(marker.exists())
        self.assertNotEqual(verify.record.current_head(self.checkout), self.head)

    def test_invalid_utf8_document_records_insufficient_without_judging(self):
        (self.checkout / 'target.txt').write_bytes(b'guard\xff\n')
        self.git('commit', '-qam', 'Add invalid UTF-8 document')
        self.head = self.git('rev-parse', 'HEAD')
        self.brief['criteria'] = [{'id': 'C1', 'documents': [
            {'path': 'target.txt', 'question': 'The document describes the guard.'},
            {'path': 'target.txt', 'question': 'The document describes the guard.'}]}]
        with mock.patch.object(verify, 'ask', side_effect=AssertionError('must not judge invalid UTF-8')):
            passed, requests = self.run_verify(source='jev')
        self.assertFalse(passed)
        self.assertEqual(requests, {})
        receipt = self.receipt()
        self.assertEqual(receipt['tests'], 'passed')
        self.assertEqual(receipt['mechanical'], 'failed')
        self.assertEqual([c['answer'] for c in receipt['criteria']], ['insufficient'] * 3)
        brief = self.root / 'brief.json'
        brief.write_text(json.dumps(self.brief))
        for script in (SCRIPTS / 'verify_claim.py', ROOT / 'skills/verify/scripts/verify_claim.py'):
            with self.subTest(script=script):
                done = self.cli(script, '--brief', str(brief), '--base', self.base, '--head', self.head,
                                '--ledger-id', self.dispatch, '--checkout', str(self.checkout), '--judge', 'host')
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertEqual(self.receipt()['mechanical'], 'failed')
                self.assertEqual([c['answer'] for c in self.receipt()['criteria']], ['insufficient'] * 3)

    def test_record_git_ignores_inherited_repository_and_config_overrides(self):
        other = self.root / 'other'
        other.mkdir()
        subprocess.run(['git', 'init', '-q', str(other)], check=True)
        expected_id = verify.record.checkout_identity(self.checkout)
        injected = {'GIT_DIR': str(other / '.git'), 'GIT_WORK_TREE': str(other),
                    'GIT_INDEX_FILE': str(other / 'index'),
                    'GIT_OBJECT_DIRECTORY': str(other / '.git/objects'),
                    'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.bare',
                    'GIT_CONFIG_VALUE_0': 'true'}
        with mock.patch.dict(os.environ, injected):
            self.assertEqual(verify.record.checkout_identity(self.checkout), expected_id)
            self.assertEqual(verify.record.current_head(self.checkout), self.head)
            self.assertEqual(verify.record.git(self.checkout, 'rev-parse', '--is-bare-repository'), 'false')

    def test_oversized_combined_evidence_records_failure_without_judging(self):
        for text, count in [('a' * 34000, 2), ('a' * 65500, 1), ('\u1ebf' * 11000, 2)]:
            with self.subTest(size=len(text.encode()), count=count):
                self.brief['tests'] = [[sys.executable, '-c', f'print({text!r})', str(index)]
                                       for index in range(count)]
                with mock.patch.object(verify, 'ask', side_effect=AssertionError('must not judge incomplete evidence')):
                    passed, requests = self.run_verify(source='jev')
                self.assertFalse(passed)
                self.assertEqual(requests, {})
                receipt = self.receipt()
                self.assertEqual(receipt['tests'], 'passed')
                self.assertEqual(receipt['mechanical'], 'failed')
                self.assertEqual(receipt['criteria'][0]['answer'], 'insufficient')
                self.assertNotIn(text, json.dumps(receipt))

    def test_oversized_committed_document_is_not_loaded_or_judged(self):
        (self.checkout / 'target.txt').write_text('\u1ebf' * 22000)
        self.git('commit', '-qam', 'Add oversized document')
        self.head = self.git('rev-parse', 'HEAD')
        self.brief['criteria'] = [{'id': 'C1', 'documents': [
            {'path': 'target.txt', 'question': 'The document describes the guard.'},
            {'path': 'target.txt', 'question': 'The document describes the guard.'}]}]
        original_git = verify.record.git

        def git(checkout, *args):
            self.assertNotEqual(args[0], 'show', 'oversized blob must not be loaded')
            return original_git(checkout, *args)

        with mock.patch.object(verify.record, 'git', side_effect=git), \
                mock.patch.object(verify, 'ask', side_effect=AssertionError('must not judge oversized document')):
            passed, requests = self.run_verify(source='jev')
        self.assertFalse(passed)
        self.assertEqual(requests, {})
        receipt = self.receipt()
        self.assertEqual(receipt['tests'], 'passed')
        self.assertEqual(receipt['mechanical'], 'failed')
        self.assertEqual([c['answer'] for c in receipt['criteria']], ['insufficient'] * 3)

    def test_json_brief_refuses_shell_full_suite_and_bad_shape(self):
        path = self.root / 'brief.json'
        for tests in [[['sh', '-c', 'test true']], [['python3', '-m', 'unittest', 'discover']], ['python3 test.py'], []]:
            with self.subTest(tests=tests):
                path.write_text(json.dumps({**self.brief, 'tests': tests}))
                with self.assertRaises(ValueError):
                    verify.load_brief(path)
        path.write_text(json.dumps(self.brief))
        self.assertEqual(verify.load_brief(path), self.brief)

    def test_module_full_suite_discovery_variants_cannot_bypass_refusal(self):
        path = self.root / 'brief.json'
        commands = [
            ['python3', '-m', 'pytest'], ['python3', '-I', '-m', 'pytest', '-q'],
            ['python3', '-mpytest'], ['python3', '-Im', 'pytest'], ['python3', '-Impytest'], ['python3', '-m', 'pytest', '-k', 'test_guard'],
            ['python3', '-m', 'pytest', 'tests'], ['pytest', '.'],
            ['python3', '-m', 'unittest'], ['python3', '-m', 'unittest', '-v'],
            ['python3', '-m', 'unittest', 'discover', '-s', 'tests'],
            ['python3', '-munittest', 'discover', '-v'], ['python3', '-BImunittest', 'discover'],
            ['python3', '-m', 'unittest.discover', '-s', 'tests'],
            ['python3', '-m', 'unittest', '-v', 'discover'],
        ]
        for argv in commands:
            with self.subTest(argv=argv):
                path.write_text(json.dumps({**self.brief, 'tests': [argv]}))
                with self.assertRaises(ValueError):
                    verify.load_brief(path)
        for argv in (['python3', '-m', 'pytest', '-q', 'tests/test_judge.py'],
                     ['python3', '-m', 'unittest', '-v', 'tests.test_judge'],
                     ['pytest', 'tests/test_judge.py::JudgeTest']):
            path.write_text(json.dumps({**self.brief, 'tests': [argv]}))
            self.assertEqual(verify.load_brief(path)['tests'], [argv])

    def test_brief_accepts_a_large_explicit_selection(self):
        path = self.root / 'selected.json'
        commands = [['python3', '-m', 'unittest', f'tests.test_{index}'] for index in range(101)]
        path.write_text(json.dumps({**self.brief, 'tests': commands[:71]}))
        self.assertEqual(verify.load_brief(path)['tests'], commands[:71])
        path.write_text(json.dumps({**self.brief, 'tests': commands}))
        with self.assertRaises(ValueError):
            verify.load_brief(path)

    def test_bad_receipt_metadata_and_symlink_storage_are_refused(self):
        record = verify.record
        with self.assertRaises(ValueError):
            record.write_verification(self.dispatch, self.head, 'passed', 'passed',
                [dict(id='criterion text', answer='yes', source='host', fallback=False)], self.checkout)
        state = self.home / '.finolabs/vibecode/state'
        state.mkdir(parents=True)
        (state / 'verification').symlink_to(self.root)
        with self.assertRaises(OSError):
            self.run_verify()

    def test_a_sandboxed_run_writes_only_its_own_receipt_without_folder_write(self):
        record = verify.record
        self.dispatch, other = self.start(), self.start()
        stored = self.home / '.finolabs/vibecode/state/verification'
        stored.mkdir(parents=True)
        stored.chmod(0o700)  # made by the wrapper before launch
        granted, real_open = self.dispatch + '.json', os.open

        def sandboxed(path, flags, mode=0o777, *, dir_fd=None):
            # The shared sandbox grants this one file: creating any other name in the folder is denied.
            if (flags & os.O_CREAT and dir_fd is not None and os.path.samestat(os.fstat(dir_fd), stored.stat())
                    and path != granted):
                raise PermissionError(1, 'Operation not permitted', path)
            return real_open(path, flags, mode, dir_fd=dir_fd)

        def write(ident, tests='passed'):
            with mock.patch('os.open', sandboxed), mock.patch('os.replace', side_effect=PermissionError(1, 'denied')):
                return record.write_verification(ident, self.head, tests, 'passed', [], self.checkout)

        write(self.dispatch, 'failed')
        write(self.dispatch)  # a later run truncates its own receipt
        path = stored / granted
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.receipt()['tests'], 'passed')
        self.assertEqual(sorted(item.name for item in stored.iterdir()), [granted])
        done = self.accept(self.dispatch)
        self.assertEqual(done.returncode, 0, done.stderr)
        with self.assertRaises(PermissionError):
            write(other)
        self.assertFalse((stored / (other + '.json')).exists())
        # A link or any other non-regular file at the granted name is refused and left as it was.
        target = self.root / 'elsewhere'
        target.write_text('kept')
        path.unlink()
        path.symlink_to(target)
        with self.assertRaises(OSError):
            write(self.dispatch)
        self.assertEqual(target.read_text(), 'kept')
        path.unlink()
        os.mkfifo(path, 0o600)
        with self.assertRaises((OSError, ValueError)):
            write(self.dispatch)
        path.unlink()
        path.write_text('{}')
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            write(self.dispatch)  # not owner-only

    def test_retire_empties_the_own_receipt_where_unlink_is_denied_and_an_empty_one_is_no_receipt(self):
        self.dispatch = self.start()
        passed, _ = self.run_verify()
        self.assertTrue(passed, self.output.getvalue())
        stored = self.home / '.finolabs/vibecode/state/verification'
        path = stored / (self.dispatch + '.json')
        # The shared sandbox keeps the folder 0700 but denies removing entries: the receipt cannot be unlinked.
        unlink_denied = mock.patch('os.unlink', side_effect=PermissionError(1, 'Operation not permitted'))
        with unlink_denied:
            verify.retire(self.dispatch)
        self.assertEqual(path.read_bytes(), b'')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileNotFoundError):
            verify.record.read_verification(self.dispatch)
        done = self.accept(self.dispatch)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('acceptance refused: current checkout head needs a passing verify receipt', done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        # The same checks as the in-place writer: a link at the name is refused and its target left alone.
        target = self.root / 'elsewhere'
        target.write_text('kept')
        path.unlink()
        path.symlink_to(target)
        with unlink_denied, self.assertRaises(OSError):
            verify.retire(self.dispatch)
        self.assertEqual(target.read_text(), 'kept')

    def test_cli_names_required_options_and_refusal_stage(self):
        for extra, message in (
            ([], 'missing --brief, --base, --head'),
            (['--base', self.base, '--head', self.head, '--brief', str(self.root / 'missing.json')],
             'invalid brief: the brief file is missing'),
            (['--base', 'branch', '--head', self.head, '--brief', 'brief.json'],
             'invalid evidence: --base is not a full commit id'),
            (['--base', self.base, '--head', self.head[:12], '--brief', 'brief.json'],
             'invalid evidence: --head is not a full commit id'),
        ):
            warning = io.StringIO()
            with mock.patch.object(sys, 'argv', ['verify_claim.py', '--ledger-id', self.dispatch, *extra]), \
                    contextlib.redirect_stderr(warning):
                self.assertEqual(verify.main(), 2)
            self.assertEqual(warning.getvalue(), 'verify_claim: refused; ' + message + '\n')

    def refusal(self, *extra):
        err = io.StringIO()
        with mock.patch.object(sys, 'argv', ['verify_claim.py', '--ledger-id', self.dispatch, '--checkout',
                                             str(self.checkout), *extra]), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(self.output):
            self.assertEqual(verify.main(), 2)
        return err.getvalue().removeprefix('verify_claim: refused; ').removesuffix('\n')

    def test_each_brief_refusal_gives_a_fixed_reason_without_the_content(self):
        path = self.root / 'brief.json'
        question = self.brief['criteria'][0]
        document = {'path': 'target.txt', 'question': 'The document names the guard.'}
        cases = [
            (b'{"private-word"', 'the brief file is not JSON'),
            (b'\xff', 'the brief file is not JSON'),
            (b' ' * (verify.LIMIT + 1), 'the brief file is over 65536 bytes'),
            (['private-word'], 'the brief is not a JSON object'),
            ({'scope': ['a']}, 'missing field: tests, criteria'),
            ({**self.brief, 'private-word': 1}, 'the brief has a field other than scope, tests and criteria'),
            ({**self.brief, 'scope': 'private-word'}, 'scope is not a list'),
            ({**self.brief, 'scope': []}, 'scope is empty'),
            ({**self.brief, 'scope': ['a', '/private-word']}, 'scope item 2 is not a relative path'),
            ({**self.brief, 'tests': 'private-word'}, 'tests is not a list'),
            ({**self.brief, 'tests': []}, 'tests is empty'),
            ({**self.brief, 'tests': [['private-word']] * 101}, 'tests has over 100 items'),
            ({**self.brief, 'tests': [['a'], 'private-word']}, 'tests item 2 is not a list of nonempty strings'),
            ({**self.brief, 'tests': [['sh', 'private-word']]}, 'tests item 1 is a shell or a full suite'),
            ({**self.brief, 'criteria': {}}, 'criteria is not a list'),
            ({**self.brief, 'criteria': [question] * 51}, 'criteria has over 50 items'),
            ({**self.brief, 'criteria': [{'id': 'private-word'}]}, 'criteria item 1 has no id of the form C1'),
            ({**self.brief, 'criteria': [question, question]}, 'criteria item 2 repeats an id'),
            ({**self.brief, 'criteria': [{'id': 'C1'}]}, 'criteria item 1 needs an id and either question or documents'),
            ({**self.brief, 'criteria': [{'id': 'C1', 'question': 7}]}, 'criteria item 1 has no question text'),
            ({**self.brief, 'criteria': [{'id': 'C1', 'question': 'private-word ' * 400}]},
             'criteria item 1 has a question over its limit'),
            ({**self.brief, 'criteria': [{'id': 'C1', 'question': 'The file /' + 'Users/private-word/a exists.'}]},
             'criteria item 1 has a question with a machine path or a secret-like value'),
            ({**self.brief, 'criteria': [{'id': 'C1', 'documents': [document]}]},
             'criteria item 1 does not list two documents'),
            ({**self.brief, 'criteria': [{'id': 'C1', 'documents': [document, {**document, 'path': '/private-word'}]}]},
             'criteria item 1 has a document without a relative path and a question'),
        ]
        for content, reason in cases:
            with self.subTest(reason=reason):
                path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
                self.assertEqual(self.refusal('--brief', str(path), '--base', self.base, '--head', self.head),
                                 'invalid brief: ' + reason)

    def test_each_evidence_refusal_gives_a_fixed_reason(self):
        path, other = self.root / 'brief.json', self.root / 'other.json'
        path.write_text(json.dumps(self.brief))
        other.write_text('private-word')
        run = ('--brief', str(path), '--head', self.head)
        whole = (*run, '--base', self.base)
        with mock.patch.object(verify, 'run_test', side_effect=AssertionError('no test may run')):
            for argv, reason in (
                (('--brief', str(path), '--base', self.base, '--head', self.base), "--head is not the checkout's head"),
                ((*run, '--base', 'f' * 40), 'git could not compare --base with --head'),
                ((*whole, '--host-answers', str(self.root / 'none.json')), 'the --host-answers file is missing'),
                ((*whole, '--host-answers', str(other)), 'the --host-answers file is not JSON'),
                (('--complete-host', str(self.root / 'none.json'), '--host-answers', str(path), '--head', self.head),
                 'the --complete-host file is missing'),
            ):
                with self.subTest(reason=reason):
                    self.assertEqual(self.refusal(*argv), 'invalid evidence: ' + reason)
        other.write_text('[]')
        self.assertEqual(self.refusal(*whole, '--host-answers', str(other)),
                         'invalid evidence: the --host-answers file is not a JSON object')

    def test_a_parser_refusal_still_retires_the_earlier_receipt(self):
        self.dispatch = self.start()
        passed, _ = self.run_verify()
        self.assertTrue(passed, self.output.getvalue())
        path = self.home / '.finolabs/vibecode/state/verification' / (self.dispatch + '.json')
        self.assertTrue(path.exists())
        # A refusal of any kind, a completion's included, leaves no earlier receipt of the dispatch it names.
        for argv in (['--ledger-id', self.dispatch, '--no-such-option'],
                     ['--ledger-id=' + self.dispatch, '--complete-host', 'packet.json', '--no-such-option'],
                     ['--ledger-id', self.dispatch, '--complete-host', str(self.root / 'missing.json'),
                      '--host-answers', str(self.root / 'missing.json'), '--head', self.head]):
            with self.subTest(argv=argv):
                passed, _ = self.run_verify()
                self.assertTrue(passed, self.output.getvalue())
                self.assertTrue(path.exists())
                with mock.patch.object(sys, 'argv', ['verify_claim.py'] + argv), \
                        contextlib.redirect_stderr(io.StringIO()):
                    try:
                        code = verify.main()
                    except SystemExit as refused:
                        code = refused.code
                self.assertEqual(code, 2)
                self.assertFalse(path.exists())

    def test_complete_host_uses_exact_saved_run(self):
        passed, requests = self.run_verify()
        packet = requests['C1']
        answer = {key: packet[key] for key in ('question', 'evidence_sha256')}
        answer.update(answer='yes', quote='one test passed')
        with contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(self.output), \
                mock.patch.object(verify, 'run_test', side_effect=AssertionError('must not rerun')):
            self.assertTrue(verify.complete_host(requests, {'C1': answer}, self.dispatch, self.head, self.checkout))
        self.assertEqual(self.receipt()['criteria'][0]['answer'], 'yes')
        self.assertFalse(self.receipt()['criteria'][0]['fallback'])
        (self.checkout / 'untracked.txt').write_text('x')
        with self.assertRaisesRegex(ValueError, '^invalid evidence: the checkout is not clean; tracked files modified: 0, '
                                                'untracked files: 1; commit them'):
            verify.complete_host(requests, {'C1': answer}, self.dispatch, self.head, self.checkout)
        (self.checkout / 'untracked.txt').unlink()
        requests['C1']['evidence'] = 'tampered'
        with self.assertRaisesRegex(ValueError, '^invalid evidence: the --complete-host packet is not the one of the last run$'):
            verify.complete_host(requests, {'C1': answer}, self.dispatch, self.head, self.checkout)

    def test_host_yes_never_replaces_failed_mechanics(self):
        self.brief['scope'] = ['other.txt']
        with mock.patch.object(verify, 'ask', return_value=dict(id='C1', answer='yes', source='host', fallback=False)):
            passed, _ = self.run_verify()
        self.assertFalse(passed)
        self.assertEqual(self.receipt()['mechanical'], 'failed')
        self.assertEqual(self.receipt()['criteria'][0]['answer'], 'yes')

    def test_packet_is_atomic_private_and_never_overwrites(self):
        packet = self.root / 'packet.json'
        verify.write_packet(packet, {'C1': {'evidence': 'data'}})
        before = packet.read_bytes()
        with self.assertRaises(FileExistsError):
            verify.write_packet(packet, {'C1': {'evidence': 'other'}})
        self.assertEqual(packet.read_bytes(), before)
        self.assertEqual(packet.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.root.glob('.verify-*')), [])

    def test_cli_host_two_phase_and_standalone_copies(self):
        brief = self.root / 'brief.json'
        brief.write_text(json.dumps(self.brief))
        requests = self.root / 'requests.json'
        done = self.cli(ROOT / 'skills/verify/scripts/verify_claim.py',
                        '--brief', str(brief), '--base', self.base, '--head', self.head,
                        '--ledger-id', self.dispatch, '--checkout', str(self.checkout),
                        '--judge', 'host', '--requests-out', str(requests))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(requests.stat().st_mode & 0o777, 0o600)
        packets = json.loads(requests.read_text())
        packet = packets['C1']
        answers = self.root / 'answers.json'
        answers.write_text(json.dumps({'C1': dict(answer='yes', quote='one test passed',
                           question=packet['question'], evidence_sha256=packet['evidence_sha256'])}))
        done = subprocess.run([sys.executable, '-I', str(SCRIPTS / 'verify_claim.py'),
                    '--complete-host', str(requests), '--host-answers', str(answers),
                    '--head', self.head, '--ledger-id', self.dispatch, '--checkout', str(self.checkout)],
                    capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.receipt()['criteria'][0]['answer'], 'yes')
        for name, skills in [('judge.py', ['delegate', 'verify', 'tidy']),
                             ('verify_claim.py', ['verify'])]:
            for skill in skills:
                self.assertEqual((ROOT / 'skills' / skill / 'scripts' / name).read_bytes(),
                                 (SCRIPTS / name).read_bytes())

    def test_record_cli_and_copies(self):
        metadata = self.root / 'criteria.json'
        metadata.write_text('[]')
        for path in [SCRIPTS / 'record.py', ROOT / 'skills/verify/scripts/record.py',
                     ROOT / 'skills/delegate/scripts/record.py', ROOT / 'skills/coding-router/scripts/record.py',
                     ROOT / 'skills/review-gate/scripts/record.py']:
            self.assertEqual(path.read_bytes(), (SCRIPTS / 'record.py').read_bytes())
            done = subprocess.run([sys.executable, '-I', str(path), 'verify', '--id', self.dispatch,
                                   '--head', self.head, '--tests', 'passed', '--mechanical', 'passed',
                                   '--checkout', str(self.checkout), '--criteria-file', str(metadata)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
        metadata.write_text('[{"question":"private"}]')
        done = subprocess.run([sys.executable, '-I', str(SCRIPTS / 'record.py'), 'verify', '--id', self.dispatch,
                               '--head', self.head, '--tests', 'passed', '--mechanical', 'passed',
                               '--checkout', str(self.checkout), '--criteria-file', str(metadata)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn('private', done.stderr)


if __name__ == '__main__':
    unittest.main()
