"""checks.py: run the stored list in order through heavy_run.py, narrow with --changed, and the local receipt."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/verify/scripts'
SCRIPT = SCRIPTS / 'checks.py'
LEDGER = ROOT / 'skills/delegate/scripts/ledger.py'

FAKE_HEAVY = """import json, subprocess, sys
args = sys.argv[1:]
with open(%r, 'a') as log:
    log.write(json.dumps(args) + '\\n')
command = args[args.index('--') + 1:]
sys.exit(subprocess.call(command))
"""

# heavy_run.py with the load and memory gates read as healthy, so only the machine-wide lock decides a start.
GATES_OPEN = ('import sys\nsys.path.insert(0, %r)\nimport heavy_run as h\n'
              'h.memory_gates_available = lambda: False\nh.read_load = lambda: 1.0\nh.read_free_gb = lambda: 8.0\n'
              'sys.exit(h.main())\n')
# A check that logs its label and the kind of heavy-job admission that recorded that label while it ran: `exclusive`
# for the machine-wide lock, `light` for a light slot (docs/specs/heavy-jobs.md, "Light slots"), else `none`.
HELD = ('import os, sys\nsys.path.insert(0, %r)\nimport heavy_run\n'
        'def ours(fd):\n    try:\n        who = heavy_run.read_record(fd)\n    finally:\n        os.close(fd)\n'
        '    return bool(who) and who["label"] == sys.argv[2]\n'
        'kind = "none"\n'
        'if any(heavy_run.slot_held(i) and ours(heavy_run.open_record(heavy_run.SLOT_NAME %% i))\n'
        '       for i in range(1, heavy_run.SLOT_MAX + 1)):\n    kind = "light"\n'
        'if heavy_run.lock_state() == "held" and ours(heavy_run.open_lock()):\n    kind = "exclusive"\n'
        'open(sys.argv[1], "a").write("%%s %%s\\n" %% (sys.argv[2], kind))\n')

MARK = """import sys
with open(sys.argv[1], 'a') as log:
    log.write(sys.argv[2] + '\\n')
sys.exit(int(sys.argv[3]))
"""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ChecksRunTest(unittest.TestCase):
    def setUp(self):
        # Keep synthetic Git config and hooks in the run's temporary area.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.home = account(self, base / 'home')
        # A synthetic environment: only the names the commands need.
        self.env = {'HOME': str(self.home), 'PATH': os.defpath + ':/usr/local/bin:/opt/homebrew/bin'}
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.host = self.home / '.finolabs/vibecode/host.md'
        self.host.parent.mkdir(parents=True, exist_ok=True)
        self.host.write_text('# Host\n')
        self.log = base / 'heavy.log'
        self.marks = base / 'marks.log'
        self.fake = base / 'fake_heavy_run.py'
        self.fake.write_text(FAKE_HEAVY % str(self.log))
        self.repo = base / 'repo'
        files = {'mark.py': MARK, 'scripts/alpha.py': 'A = 1\n', 'docs/notes.md': 'notes\n',
                 'tests/__init__.py': '', 'tests/test_alpha.py': ("import unittest\nALPHA = 'scripts/alpha.py'\n\n\n"
                                         "class Alpha(unittest.TestCase):\n    def test_named(self):\n        pass\n"),
                 'tests/test_other.py': "print('unrelated')\n"}
        for relative, text in files.items():
            path = self.repo / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git('init', '-q', '-b', 'main')
        self.git('add', '.')
        self.commit('Create fixture')
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)

    def git(self, *argv):
        env = dict(self.env, GIT_CONFIG_NOSYSTEM='1')
        return subprocess.run(['git', *argv], cwd=self.repo, env=env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, message):
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com', 'commit', '-qm', message)

    def module(self):
        self.assertTrue(SCRIPT.is_file(), 'checks.py is missing')
        module = load('checks_test', SCRIPT)
        module.HEAVY = self.fake
        return module

    def code(self):
        return load('project_progress_for_checks_run', SCRIPTS / 'project_progress.py').repository_code(self.repo)

    def mark(self, name, exit_code=0):
        return [sys.executable, 'mark.py', str(self.marks), name, str(exit_code)]

    def store(self, *checks, receipt=False, light=()):
        self.store_file(*checks, receipt=receipt, light=light)

    def legacy(self, *checks, receipt=False):
        """A `## Checks` section as 0.2.4 wrote it in host.md; it is never read."""
        code = self.code()
        lines = ''.join('- %s: %s = %s\n' % (code, name, json.dumps(argv, separators=(',', ':')))
                        for name, argv in checks)
        if receipt:
            lines += '- %s: local-receipt = on\n' % code
        self.host.write_text('# Host\n\n## Checks\n\n' + lines + '\n')

    def run_cli(self, module, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def launched(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def marked(self):
        return self.marks.read_text().split() if self.marks.exists() else []

    def receipt(self, head=None):
        return (self.home / '.finolabs/vibecode/state/checks-receipts' / self.code()
                / ((head or self.git('rev-parse', 'HEAD')) + '.json'))

    # The run

    def test_the_launch_form_is_heavy_run_with_an_isolated_interpreter_and_no_shell(self):
        module = load('checks_form', SCRIPT)
        self.assertEqual(module.HEAVY, SCRIPTS / 'heavy_run.py')
        self.assertTrue(module.HEAVY.is_file())
        self.assertEqual(module.launch_argv('lint', ['make', 'lint']),
                         [sys.executable, '-I', str(SCRIPTS / 'heavy_run.py'), 'run', '--label', 'check lint',
                          '--', 'make', 'lint'])

    def test_run_launches_each_check_in_order_through_heavy_run(self):
        self.store(('first', self.mark('first')), ('second', self.mark('second')))
        code, out, err = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.marked(), ['first', 'second'])
        self.assertEqual([args[:4] for args in self.launched()],
                         [['run', '--label', 'check first', '--'], ['run', '--label', 'check second', '--']])
        self.assertEqual(self.launched()[0][4:], self.mark('first'))
        self.assertIn('2 checks passed', out)

    def test_run_stops_at_the_first_failure_and_names_it(self):
        self.store(('a', self.mark('a')), ('b', self.mark('b', 3)), ('c', self.mark('c')))
        code, out, err = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 1)
        self.assertEqual(self.marked(), ['a', 'b'])
        self.assertIn('check b failed with exit code 3', out + err)

    def test_waiting_output_is_live_and_large_check_output_is_bounded(self):
        module = self.module()
        ack = self.repo / "waiting-seen"
        script = self.repo / "verbose_check.py"
        script.write_text(
            "from pathlib import Path\nimport sys, time\n"
            "print('heavy_run: waiting on load', flush=True)\n"
            "deadline = time.monotonic() + 3\n"
            "while not Path('waiting-seen').exists():\n"
            "    if time.monotonic() > deadline: raise SystemExit(4)\n"
            "    time.sleep(0.02)\n"
            "print('synthetic check detail café\\n' * 200, end='')\n"
            "print('long-line ' * 4000)\n"
            "print('last diagnostic')\n"
            "raise SystemExit(int(sys.argv[1]))\n")

        class AcknowledgeWaiting(io.StringIO):
            def flush(self):
                if "heavy_run: waiting on load" in self.getvalue():
                    ack.touch()

        for status in (0, 3):
            with self.subTest(status=status):
                ack.unlink(missing_ok=True)
                self.store(("details", [sys.executable, script.name, str(status)]), receipt=True)
                out = AcknowledgeWaiting()
                with contextlib.redirect_stdout(out):
                    code = module.main(["run"])
                report = out.getvalue()
                self.assertTrue(ack.exists(), report)
                self.assertEqual(code, int(status != 0), report)
                self.assertTrue(report.startswith("heavy_run: waiting on load\n"), report)
                self.assertLess(len(report.encode()), 8192)
                self.assertIn("last diagnostic", report)
                self.assertIn("use --full", report)
                if status:
                    self.assertIn("check details failed with exit code 3", report)

    def test_run_without_a_stored_list_refuses_and_runs_nothing(self):
        code, out, err = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 2)
        self.assertIn('no checks', out + err)
        self.assertEqual(self.launched(), [])

    def test_an_invalid_stored_list_runs_nothing(self):
        import hashlib
        self.store_file(('test', ['make', 'test']))
        raw = json.dumps({'version': 1, 'checks': [{'name': 'test', 'argv': ['sh', '-c', 'x']}],
                          'local_receipt': False}).encode()
        (self.repo / '.finolabs/vibecode/checks.json').write_bytes(raw)
        invalid = load('checks_list_invalid', SCRIPTS / 'checks_list.py')
        invalid.write_approved(self.code(), hashlib.sha256(raw).hexdigest(),
                               invalid.store.identity_digest(invalid.layout(self.repo)[0]))
        code, _, _ = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 3)
        self.assertEqual(self.launched(), [])

    def test_a_legacy_section_in_host_md_runs_nothing(self):
        for receipt in (False, True):
            with self.subTest(receipt=receipt):
                self.legacy(('a', self.mark('a')), receipt=receipt)
                module = self.module()
                code, out, err = self.run_cli(module, 'run')
                self.assertEqual(code, 2)
                self.assertIn('no checks (no entry)', out + err)
                self.assertEqual(self.launched(), [])
                self.assertFalse(self.receipt().exists())
                code, out, _ = self.run_cli(module, 'show')
                self.assertEqual(code, 0)
                self.assertNotIn('local receipt: on', out)

    def test_show_prints_the_list_and_the_mode(self):
        self.store(('lint', ['make', 'lint']), receipt=True)
        code, out, err = self.run_cli(self.module(), 'show')
        self.assertEqual(code, 0, err)
        self.assertIn('lint = ["make","lint"]', out)
        self.assertIn('local receipt: on', out)
        self.assertEqual(self.launched(), [])

    # The project file

    def store_file(self, *checks, receipt=False, approve=True, light=()):
        """Write the project file as checks_setup.py apply does: 0700 folders, a 0600 file, its approved digest and
        the exclude line that keeps it out of the working tree's status."""
        import hashlib
        reader = load('checks_list_store', SCRIPTS / 'checks_list.py')
        raw = reader.render_project([[name, argv] for name, argv in checks], receipt, frozenset(light))
        folder = self.repo / '.finolabs/vibecode'
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.repo / '.finolabs', 0o700)
        os.chmod(folder, 0o700)
        (folder / 'checks.json').write_bytes(raw)
        os.chmod(folder / 'checks.json', 0o600)
        if approve:
            reader.write_approved(self.code(), hashlib.sha256(raw).hexdigest(),
                                  reader.store.identity_digest(reader.layout(self.repo)[0]))
        exclude = self.repo / '.git/info/exclude'
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text('.finolabs/\n')
        return raw

    def test_run_reads_the_approved_project_file(self):
        self.legacy(('legacy', self.mark('legacy')), receipt=True)
        self.store_file(('first', self.mark('first')), ('second', self.mark('second')))
        code, out, err = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.marked(), ['first', 'second'])

    def test_a_receipt_is_written_from_the_project_file(self):
        self.store_file(('a', self.mark('a')), receipt=True)
        code, out, err = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 0, err)
        self.assertIn('local receipt written', out)
        self.assertTrue(self.receipt().exists())

    def test_a_file_committed_on_a_branch_runs_nothing(self):
        self.store_file(('a', self.mark('a')), receipt=True)
        self.git('checkout', '-qb', 'side')
        (self.repo / '.finolabs/vibecode/checks.json').write_bytes(
            load('checks_list_branch', SCRIPTS / 'checks_list.py').render_project([['a', self.mark('b')]], True))
        self.git('add', '-f', '.finolabs/vibecode/checks.json')
        self.commit('Supply a check list')
        self.git('checkout', '-q', 'main')
        self.git('checkout', '-q', 'side')
        module = self.module()
        code, out, err = self.run_cli(module, 'run')
        self.assertEqual(code, 3)
        self.assertIn('changed since it was approved', out + err)
        self.assertIn('checks_setup.py auto', out + err)
        self.assertEqual(self.launched(), [])
        self.assertFalse(self.receipt().exists())
        code, out, _ = self.run_cli(module, 'show')
        self.assertIn('changed since it was approved', out)
        self.assertNotIn('local receipt: on', out)

    def test_an_unapproved_file_runs_nothing(self):
        self.store_file(('a', self.mark('a')), approve=False)
        code, out, err = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 3)
        self.assertIn('changed since it was approved', out + err)
        self.assertEqual(self.launched(), [])

    def test_an_approval_of_another_checkout_with_the_same_code_runs_nothing(self):
        import hashlib
        import json as _json
        self.store_file(('a', self.mark('a')))
        reader = load('checks_list_bound', SCRIPTS / 'checks_list.py')
        raw = (self.repo / '.finolabs/vibecode/checks.json').read_bytes()
        code = self.code()
        with self.assertRaises(ValueError):  # an identity whose code differs is refused at write time
            reader.write_approved(code, hashlib.sha256(raw).hexdigest(), 'f' * 64)
        with reader.dr.data_folder(reader.APPROVED, private=True) as folder:
            # Another checkout whose eight-character code collides: same code, another full digest.
            other = code + 'e' * 56
            reader.dr.atomic_write(folder, code + '.json', _json.dumps(
                {'sha256': hashlib.sha256(raw).hexdigest(), 'approved': 1, 'identity': other}).encode())
        status, out, err = self.run_cli(self.module(), 'run')
        self.assertEqual(status, 3)
        self.assertIn('changed since it was approved', out + err)
        with reader.dr.data_folder(reader.APPROVED, private=True) as folder:
            # A record written before 0.3.1 has no binding and still counts.
            reader.dr.atomic_write(folder, code + '.json', _json.dumps(
                {'sha256': hashlib.sha256(raw).hexdigest(), 'approved': 1}).encode())
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)

    # --changed

    def unittest_check(self):
        return [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests']

    def test_changed_narrows_python_test_modules_and_runs_the_rest_whole(self):
        self.store(('unit', self.unittest_check()), ('other', self.mark('other')))
        self.git('checkout', '-qb', 'work')
        (self.repo / 'scripts/alpha.py').write_text('A = 2\n')
        self.git('add', '.')
        self.commit('Change alpha')
        code, out, err = self.run_cli(self.module(), 'run', '--changed', '--base', 'main')
        self.assertEqual(code, 0, err)
        launched = [args[args.index('--') + 1:] for args in self.launched()]
        self.assertEqual(launched, [[*self.unittest_check(), '--pattern', 'test_alpha.py'], self.mark('other')])
        self.assertEqual(self.marked(), ['other'])

    def change_alpha(self):
        self.git('checkout', '-qb', 'work')
        (self.repo / 'scripts/alpha.py').write_text('A = 2\n')
        self.git('add', '.')
        self.commit('Change alpha')

    def changed_launches(self, check):
        self.log.unlink(missing_ok=True)
        self.store(('unit', check))
        code, _, err = self.run_cli(self.module(), 'run', '--changed', '--base', 'main')
        return code, err, [args[args.index('--') + 1:] for args in self.launched()]

    def test_changed_narrows_only_the_supported_unittest_forms(self):
        self.change_alpha()
        py = sys.executable
        narrowed = [py, '-m', 'unittest', 'discover', '-s', 'tests', '--pattern', 'test_alpha.py']
        # The stored-list guard refuses any `-p...` argument after an interpreter, so the -p forms are checked
        # on the selector itself below; the forms a list can hold run end to end.
        code, err, launched = self.changed_launches([py, '-m', 'unittest', 'discover', '-s', 'tests'])
        self.assertEqual(code, 0, err)
        self.assertEqual(launched, [narrowed])
        module = self.module()
        for tail in (['discover', '-s', 'tests'], ['discover', '-s', 'tests', '-p', 'test_*.py'],
                     ['discover', '-p', 'test_*.py', '-s', 'tests']):
            with self.subTest(selector=tail):
                self.assertTrue(module.narrowable([py, '-m', 'unittest', *tail]))

    def test_changed_runs_every_other_unittest_form_whole(self):
        self.change_alpha()
        py = sys.executable
        for tail in ([], ['discover'], ['discover', '-s', 'other_tests'], ['tests.test_alpha', 'tests.test_other'],
                     ['discover', '-v'], ['-v'], ['discover', '-s', 'tests', '-s', 'tests'], ['discover', '-t', '.'],
                     ['discover', 'tests'], ['discover', '-s'], ['tests.test_alpha']):
            with self.subTest(tail=tail):
                check = [py, '-m', 'unittest', *tail]
                _, _, launched = self.changed_launches(check)
                self.assertEqual(launched, [check])
        module = self.module()
        for tail in (['discover', '-s', 'tests', '-p', 'check_*.py'], ['discover', '-p', '*_test.py'],
                     ['discover', '-p', 'test_*.py', '-p', 'test_*.py'], ['discover', '-p'],
                     ['discover', '--pattern', 'test_*.py'], ['discover', '-s', 'other_tests'], [], ['discover'],
                     ['discover', '-p', 'test_*.py'],
                     ['tests.test_alpha', 'tests.test_other'], ['discover', '-v'], ['-v']):
            with self.subTest(selector=tail):
                self.assertFalse(module.narrowable([py, '-m', 'unittest', *tail]))
        self.assertFalse(module.narrowable(['make', '-m', 'unittest']))

    def test_changed_runs_whole_when_discovery_would_find_tests_the_selector_cannot_see(self):
        self.change_alpha()
        check = [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests']
        layouts = {
            'a test package': ('tests/security/__init__.py', ''),
            'a test in a sub-folder': ('tests/security/test_failure.py', 'import unittest\n'),
            'a test*.py name outside test_*.py': ('tests/testsecurity.py', 'import unittest\n'),
        }
        for name, (path, text) in layouts.items():
            with self.subTest(name):
                target = self.repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
                _, _, launched = self.changed_launches(check)
                self.assertEqual(launched, [check])
                if target.parent != self.repo / 'tests':
                    shutil.rmtree(target.parent)  # discovery may have left a __pycache__ there
                else:
                    target.unlink()
        _, _, launched = self.changed_launches(check)
        self.assertEqual(launched, [[*check, '--pattern', 'test_alpha.py']])

    def test_changed_keeps_the_import_context_of_the_whole_run(self):
        self.change_alpha()
        (self.repo / 'helper.py').write_text("raise RuntimeError('the root helper was imported')\n")
        (self.repo / 'tests/helper.py').write_text("VALUE = 'tests'\n")
        test = self.repo / 'tests/test_alpha.py'
        test.write_text("import helper\nassert helper.VALUE == 'tests'\nassert __name__ == 'test_alpha'\n"
                        + test.read_text())
        code, err, launched = self.changed_launches(self.unittest_check())
        self.assertEqual(code, 0, err)
        self.assertEqual(launched, [[*self.unittest_check(), '--pattern', 'test_alpha.py']])

    def test_narrowing_replaces_a_stored_pattern_rather_than_adding_a_second(self):
        module = self.module()
        stored = [sys.executable, '-m', 'unittest', 'discover', '-p', 'test_*.py', '-s', 'tests']
        self.assertEqual(module.discovery_without_pattern(stored),
                         [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'])

    def test_changed_skips_python_tests_no_module_names_and_says_why(self):
        self.store(('unit', self.unittest_check()), ('other', self.mark('other')))
        self.git('checkout', '-qb', 'work')
        (self.repo / 'docs/notes.md').write_text('changed\n')
        self.git('add', '.')
        self.commit('Change notes')
        code, out, err = self.run_cli(self.module(), 'run', '--changed', '--base', 'main')
        self.assertEqual(code, 0, err)
        self.assertIn('skipped unit: no Python test module names a changed file', out)
        self.assertEqual(self.marked(), ['other'])

    def test_changed_with_nothing_changed_skips_every_check(self):
        self.store(('other', self.mark('other')))
        code, out, err = self.run_cli(self.module(), 'run', '--changed', '--base', 'main')
        self.assertEqual(code, 0, err)
        self.assertIn('skipped other: no changed files', out)
        self.assertEqual(self.launched(), [])

    def test_changed_refuses_an_unknown_or_unsafe_base(self):
        self.store(('other', self.mark('other')))
        for base in ('no-such-ref', '--output=x', 'a..b'):
            with self.subTest(base=base):
                code, _, _ = self.run_cli(self.module(), 'run', '--changed', '--base=' + base)
                self.assertEqual(code, 2)
        self.assertEqual(self.launched(), [])

    # The local receipt

    def test_a_passing_whole_run_on_a_clean_tree_writes_the_receipt(self):
        self.store(('a', self.mark('a')), receipt=True)
        module = self.module()
        code, out, err = self.run_cli(module, 'run')
        self.assertEqual(code, 0, err)
        record = json.loads(self.receipt().read_text())
        checks_list = load('checks_list_for_run', SCRIPTS / 'checks_list.py')
        self.assertEqual({k: record[k] for k in ('kind', 'code', 'head', 'digest')},
                         {'kind': 'checks', 'code': self.code(), 'head': self.git('rev-parse', 'HEAD'),
                          'digest': checks_list.list_digest([('a', self.mark('a'))])})
        self.assertEqual(self.receipt().stat().st_mode & 0o777, 0o600)
        self.assertIn('local receipt written', out)

    def test_two_heads_keep_their_receipts_and_each_can_be_read(self):
        self.store(('a', self.mark('a')), receipt=True)
        module = self.module()
        self.assertEqual(self.run_cli(module, 'run')[0], 0)
        first = self.git('rev-parse', 'HEAD')
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com',
                 'commit', '-q', '--allow-empty', '-m', 'Advance head')
        second = self.git('rev-parse', 'HEAD')
        self.assertEqual(self.run_cli(module, 'run')[0], 0)
        for head in (first, second):
            with self.subTest(head=head):
                self.assertTrue(self.receipt(head).is_file())
                self.assertEqual(module.cl.receipt_status(self.code(), head, self.repo), (True, 'matches'))

    def test_a_legacy_receipt_is_read_and_survives_a_run_at_another_head(self):
        self.store(('a', self.mark('a')), receipt=True)
        module = self.module()
        head = 'a' * 40
        legacy = self.receipt(head).parent.with_suffix('.json')
        legacy.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        legacy.write_text(json.dumps(dict(kind='checks', code=self.code(), head=head, created=1,
                                          digest=module.cl.list_digest([('a', self.mark('a'))]))))
        legacy.chmod(0o600)
        self.assertEqual(module.cl.receipt_status(self.code(), head, self.repo), (True, 'matches'))
        self.assertEqual(self.run_cli(module, 'run')[0], 0)
        self.assertEqual(module.cl.receipt_status(self.code(), head, self.repo), (True, 'matches'))

    def test_writing_a_receipt_prunes_the_oldest_of_twenty(self):
        self.store(('a', self.mark('a')), receipt=True)
        folder = self.receipt().parent
        folder.parent.mkdir(parents=True, mode=0o700)
        folder.mkdir(mode=0o700)
        module = self.module()
        digest = module.cl.list_digest([('a', self.mark('a'))])
        for n in reversed(range(20)):
            head = f'{n:040x}'
            path = self.receipt(head)
            path.write_text(json.dumps(dict(kind='checks', code=self.code(), head=head, created=n + 1, digest=digest)))
            path.chmod(0o600)
            os.utime(path, (n + 1, n + 1))
        self.assertEqual(self.run_cli(module, 'run')[0], 0)
        self.assertEqual(len(list(folder.glob('*.json'))), 20)
        self.assertFalse(self.receipt('0' * 40).exists())
        self.assertTrue(self.receipt('1'.zfill(40)).exists())
        self.assertTrue(self.receipt().exists())

    def test_a_dirty_tree_writes_no_receipt_and_says_why(self):
        self.store(('a', self.mark('a')), receipt=True)
        (self.repo / 'untracked.txt').write_text('x\n')
        code, out, _ = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 0)
        self.assertFalse(self.receipt().exists())
        self.assertIn('no local receipt: the working tree is not clean (tracked files modified: 0, untracked files: 1; commit '
                      'them, or write generated files to a git-ignored folder)', out)
        self.assertNotIn('untracked.txt', out)

    def test_a_moved_head_writes_no_receipt(self):
        self.store(('a', self.mark('a')), receipt=True)
        module = self.module()
        original = module.run_one

        def moving(name, argv, root, *, report=None):
            result = original(name, argv, root, report=report)
            self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com',
                     'commit', '-q', '--allow-empty', '-m', 'Move')
            return result

        module.run_one = moving
        code, out, _ = self.run_cli(module, 'run')
        self.assertEqual(code, 0)
        self.assertFalse(self.receipt().exists())
        self.assertIn('no local receipt: the head moved during the run', out)

    def test_a_narrowed_run_writes_no_receipt(self):
        self.store(('a', self.mark('a')), receipt=True)
        self.git('checkout', '-qb', 'work')
        (self.repo / 'docs/notes.md').write_text('changed\n')
        self.git('add', '.')
        self.commit('Change notes')
        code, out, _ = self.run_cli(self.module(), 'run', '--changed', '--base', 'main')
        self.assertEqual(code, 0)
        self.assertFalse(self.receipt().exists())
        self.assertIn('no local receipt: a --changed run covers only part of the list', out)

    def test_a_failing_check_writes_no_receipt(self):
        self.store(('a', self.mark('a', 1)), receipt=True)
        code, out, _ = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 1)
        self.assertFalse(self.receipt().exists())
        self.assertIn('no local receipt: a check failed', out)

    def baseline_fixture(self, base_code, head_code=1, *, touched=None):
        self.git('rm', '-rq', 'tests', 'scripts', 'mark.py')
        script = self.repo / 'lint.sh'
        script.write_text('#!/bin/sh\nread -r label code < app-state\nprintf "%s\\n" "$label" >> "$1"\nexit "$code"\n')
        script.chmod(0o755)
        state = self.repo / 'app-state'
        state.write_text(f'base {base_code}\n')
        self.git('add', '.')
        self.commit('Add non-Python check')
        base = self.git('rev-parse', 'HEAD')
        state.write_text(f'head {head_code}\n')
        if touched:
            with (self.repo / touched).open('a', encoding='utf-8') as changed:
                changed.write('# changed check definition\n')
        self.git('add', '.')
        self.commit('Change the application')
        self.store(('lint', ['./lint.sh', str(self.marks)]), ('later', ['/bin/echo', 'later ran']), receipt=True)
        return base

    def test_matching_base_failure_writes_a_base_bound_local_receipt(self):
        base = self.baseline_fixture(2, 2)
        code, out, err = self.run_cli(self.module(), 'run', '--baseline', base)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.marked(), ['head', 'base'])
        self.assertIn('later ran', out)
        self.assertIn('check lint failed before', out)
        self.assertIn('1 check failed before', out)
        self.assertTrue(self.receipt().is_file())
        self.assertEqual(self.git('worktree', 'list', '--porcelain').count('worktree '), 1)
        self.git('remote', 'add', 'origin', 'https://github.com/acme/demo.git')
        merge_check = load('merge_check_for_baseline', ROOT / 'skills/review-gate/scripts/merge_check.py')
        head = self.git('rev-parse', 'HEAD')
        self.assertEqual(merge_check.local_receipt(head, 'acme/demo', base=base),
                         (True, '1 check failed before (lint)'))
        self.assertFalse(merge_check.local_receipt(head, 'acme/demo', base='f' * 40)[0])
        self.assertFalse(merge_check.local_receipt(head, 'acme/demo')[0])
        pr = {'state': 'OPEN', 'headRefOid': head, 'baseRefOid': base, 'author': {'login': 'owner'},
              'comments': [], 'reviews': [], 'statusCheckRollup': [], 'mergeStateStatus': 'CLEAN', 'body': ''}
        _, lines = merge_check.evaluate(pr, lambda who: True, adopted=False, repo='acme/demo',
                                        local_receipt=lambda h, r: merge_check.local_receipt(h, r, base=base))
        self.assertIn(f'ok    checks: local receipt ({head[:12]}); 1 check failed before (lint)', lines)

    def test_a_passing_or_differently_failing_base_still_refuses(self):
        original = self.git('rev-parse', 'HEAD')
        for base_code, head_code in ((0, 1), (3, 1), (127, 1), (127, 127), (75, 75), (124, 124)):
            with self.subTest(base_code=base_code, head_code=head_code):
                self.git('reset', '--hard', original)
                if self.marks.exists():
                    self.marks.unlink()
                base = self.baseline_fixture(base_code, head_code)
                code, out, _ = self.run_cli(self.module(), 'run', '--baseline', base)
                self.assertEqual(code, 1)
                self.assertEqual(self.marked(), ['head', 'base'] if head_code == 1 else ['head'])
                self.assertNotIn('failed before', out)
                self.assertFalse(self.receipt().exists())

    def test_unittest_comparison_requires_complete_known_failures(self):
        (self.repo / 'tests/test_alpha.py').write_text("""import os
from pathlib import Path
import unittest

state = Path('app-state').read_text()
if state == 'unreadable':
    os._exit(1)

class Alpha(unittest.TestCase):
    def test_old(self):
        self.assertNotIn('a', state)

    def test_other(self):
        self.assertNotIn('b', state)

    def test_new(self):
        self.assertNotIn('c', state)
""")
        (self.repo / 'unit.py').write_text("import unittest\nunittest.main(module='tests.test_alpha')\n")
        (self.repo / '.gitignore').write_text("__pycache__/\n")
        command = [sys.executable, '-m', 'unittest', 'tests.test_alpha']
        for base_state, head_state, argv, expected in (
                ('ab', 'a', command, 0),
                ('ab', 'ac', command, 1),
                ('ab', 'unreadable', command, 1),
                ('unreadable', 'a', command, 1),
                ('unreadable', 'unreadable', command, 1),
                ('a', 'c', [sys.executable, 'unit.py'], 1)):
            with self.subTest(base=base_state, head=head_state, argv=argv):
                state = self.repo / 'app-state'
                state.write_text(base_state)
                with (self.repo / 'docs/notes.md').open('a') as notes:
                    notes.write('base change\n')
                self.git('add', '.')
                self.commit('Set base test behavior')
                base = self.git('rev-parse', 'HEAD')
                state.write_text(head_state)
                with (self.repo / 'docs/notes.md').open('a') as notes:
                    notes.write('head change\n')
                self.git('add', '.')
                self.commit('Change test behavior through application state')
                self.store(('unit', argv), receipt=True)
                code, out, _ = self.run_cli(self.module(), 'run', '--baseline', base)
                self.assertEqual(code, expected, out)
                self.assertEqual('check unit failed before' in out, expected == 0)
                self.assertEqual(self.receipt().exists(), expected == 0)

    def test_a_touched_check_or_unavailable_base_still_refuses(self):
        base = self.baseline_fixture(1, touched='lint.sh')
        for commit in (base, 'f' * 40):
            with self.subTest(commit=commit):
                code, out, _ = self.run_cli(self.module(), 'run', '--baseline', commit)
                self.assertEqual(code, 1)
                self.assertNotIn('failed before', out)
                self.assertFalse(self.receipt().exists())
        self.assertEqual(self.marked(), ['head', 'head'])

    def test_a_changed_build_definition_still_refuses(self):
        base = self.baseline_fixture(1, touched='package.json')
        code, out, _ = self.run_cli(self.module(), 'run', '--baseline', base)
        self.assertEqual(code, 1)
        self.assertNotIn('failed before', out)
        self.assertFalse(self.receipt().exists())
        self.assertEqual(self.marked(), ['head'])

    def gate(self):
        """A check whose result flips with a flag file outside the repository: same list, same head."""
        script = self.temp_base() / 'gate.py'
        script.write_text('import os, sys\nsys.exit(1 if os.path.exists(sys.argv[1]) else 0)\n')
        flag = self.temp_base() / 'fail.flag'
        return [sys.executable, str(script), str(flag)], flag

    def temp_base(self):
        return Path(self.temp.name).resolve()

    def test_a_failed_full_rerun_removes_the_receipt_and_the_merge_check_blocks(self):
        argv, flag = self.gate()
        self.store(('gate', argv), receipt=True)
        self.git('remote', 'add', 'origin', 'https://github.com/acme/demo.git')
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        self.assertTrue(self.receipt().exists())
        merge_check = load('merge_check_for_rerun', ROOT / 'skills/review-gate/scripts/merge_check.py')
        head = self.git('rev-parse', 'HEAD')
        self.assertEqual(merge_check.local_receipt(head, 'acme/demo'), (True, 'matches'))
        flag.write_text('x\n')
        code, out, _ = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 1)
        self.assertFalse(self.receipt().exists())
        pr = {'state': 'OPEN', 'headRefOid': head, 'author': {'login': 'owner'}, 'comments': [], 'reviews': [],
              'statusCheckRollup': [], 'mergeStateStatus': 'CLEAN', 'body': ''}
        ok, lines = merge_check.evaluate(pr, lambda who: True, adopted=False,
                                         local_receipt=merge_check.local_receipt, repo='acme/demo')
        self.assertFalse(ok)
        self.assertIn('BLOCK checks: none reported; local receipt: no local receipt', lines)

    def test_a_full_run_removes_the_old_receipt_before_the_first_check(self):
        self.store(('a', self.mark('a')), receipt=True)
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        self.assertTrue(self.receipt().exists())
        module = self.module()
        original, seen = module.run_one, []

        def watching(name, argv, root, *, report=None):
            seen.append(self.receipt().exists())
            return original(name, argv, root, report=report)

        module.run_one = watching
        self.assertEqual(self.run_cli(module, 'run')[0], 0)
        self.assertEqual(seen, [False])
        self.assertTrue(self.receipt().exists())

    def test_a_dirty_full_run_also_drops_the_old_receipt(self):
        self.store(('a', self.mark('a')), receipt=True)
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        (self.repo / 'untracked.txt').write_text('x\n')
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        self.assertFalse(self.receipt().exists())

    def test_a_changed_run_neither_writes_nor_removes_the_receipt(self):
        argv, flag = self.gate()
        self.store(('gate', argv), receipt=True)
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        receipt = self.receipt()
        before = receipt.read_bytes()
        flag.write_text('x\n')
        self.git('checkout', '-qb', 'work')
        (self.repo / 'docs/notes.md').write_text('changed\n')
        self.git('add', '.')
        self.commit('Change notes')
        code, _, _ = self.run_cli(self.module(), 'run', '--changed', '--base', 'main')
        self.assertEqual(code, 1)
        self.assertEqual(receipt.read_bytes(), before)

    # One full run at a time
    BUSY = ("checks: WAIT: another full run of this repository's checks still runs, for %s so far; no check ran. "
            "Run the same command again.\n")
    WAITS = "checks: waiting for another full run of this repository's checks, which has run %s; waiting up to %s\n"

    def impatient(self):
        """A module whose wait for the other full run is already over."""
        module = self.module()
        module.FULL_RUN_WAIT = 0
        return module

    def lock_path(self):
        return self.home / '.finolabs/vibecode/state/checks-receipts' / (self.code() + '.lock')

    def test_a_second_full_run_never_runs_beside_the_first(self):
        argv, flag = self.gate()
        self.store(('gate', argv), receipt=True)
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)  # an old receipt exists
        flag.write_text('x\n')  # run A will fail
        first = self.module()
        original, inner = first.run_one, []

        def during(name, check, root, *, report=None):
            # A has removed the old receipt and is running its check; B starts now and must not run.
            second = self.impatient()
            inner.append(self.run_cli(second, 'run'))
            inner.append(len(self.launched()))
            return original(name, check, root, report=report)

        first.run_one = during
        code, _, _ = self.run_cli(first, 'run')
        self.assertEqual(code, 1)
        (b_code, b_out, b_err), launches = inner
        self.assertEqual(b_code, 75)
        self.assertRegex(b_err.splitlines(True)[-1], '^' + re.escape(self.BUSY).replace('%s', '[0-9]+ s') + '$')
        self.assertEqual(launches, 1)  # B launched nothing; only A's first run before it
        self.assertFalse(self.receipt().exists())
        self.assertEqual(self.lock_path().stat().st_mode & 0o777, 0o600)

    def test_sequential_runs_each_take_the_lock_and_a_failed_rerun_leaves_no_receipt(self):
        argv, flag = self.gate()
        self.store(('gate', argv), receipt=True)
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        self.assertTrue(self.receipt().exists())
        flag.write_text('x\n')
        code, _, err = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 1, err)
        self.assertNotIn('in progress', err)
        self.assertFalse(self.receipt().exists())

    def test_a_held_lock_waits_before_removing_the_receipt_or_launching(self):
        import fcntl
        self.store(('a', self.mark('a')), receipt=True)
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        before = self.receipt().read_bytes()
        launches = len(self.launched())
        with open(self.lock_path(), 'a') as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held.write(str(int(time.time()) - 1260))
            held.flush()
            code, _, err = self.run_cli(self.impatient(), 'run')
            self.assertEqual((code, err), (75, self.WAITS % ('21 min', '0 s') + self.BUSY % '21 min'))
            self.assertEqual(self.receipt().read_bytes(), before)
            self.assertEqual(len(self.launched()), launches)
            # --changed takes no lock.
            code, out, err = self.run_cli(self.module(), 'run', '--changed', '--base', 'main')
            self.assertEqual(code, 0, err)

    def test_a_run_waits_for_the_other_full_run_says_so_once_and_then_runs(self):
        import fcntl
        self.store(('a', self.mark('a')), receipt=True)
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        self.assertEqual(self.lock_path().read_bytes(), b'')  # an ended run leaves no start time behind
        module, polls = self.module(), []
        held = open(self.lock_path(), 'a')
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def sleep(seconds):
            polls.append(seconds)
            if len(polls) == 3:
                held.close()

        with mock.patch.object(module.time, 'sleep', side_effect=sleep):
            code, out, err = self.run_cli(module, 'run')
        self.assertEqual((code, err), (0, self.WAITS % ('an unknown time', '9 min')))
        self.assertEqual(len(polls), 3)
        self.assertIn('local receipt written', out)

    def test_an_unsafe_lock_file_refuses(self):
        self.store(('a', self.mark('a')), receipt=True)
        self.assertEqual(self.run_cli(self.module(), 'run')[0], 0)
        lock = self.lock_path()
        lock.unlink()
        lock.symlink_to(self.temp_base() / 'elsewhere.lock')
        code, _, err = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 2)
        self.assertIn('checks: refused:', err)
        self.assertFalse((self.temp_base() / 'elsewhere.lock').exists())

    def test_with_the_mode_off_no_receipt_is_written_or_mentioned(self):
        self.store(('a', self.mark('a')))
        code, out, _ = self.run_cli(self.module(), 'run')
        self.assertEqual(code, 0)
        self.assertFalse(self.receipt().exists())
        self.assertNotIn('receipt', out.replace(str(ROOT), ''))  # the checkout's own path may contain the word

    # A dispatch receipt: `run --dispatch <id>` writes the verification receipt `ledger.py finish` reads

    def ledger(self, *args):
        # FNL_WORKTREE_CLEAN=manual: `start` and `finish` spawn no detached cleaner that could still write into the
        # temporary home while its cleanup runs (`OSError: Directory not empty` on CI, PR 429).
        return subprocess.run([sys.executable, '-I', str(LEDGER), *args], capture_output=True, text=True,
                              env={**self.env, 'FNL_WORKTREE_CLEAN': 'manual'})

    def dispatch(self, checkout):
        done = self.ledger('start', '--project', 'demo', '--task', 'add parser', '--kind', 'implement', '--grade',
                           'medium', '--agent', 'codex', '--model', 'm1', '--budget', '40', '--level', '2', '--checkout', str(checkout))
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def accept(self, ident, checkout):
        return self.ledger('finish', ident, '--outcome', 'accepted', '--checkout', str(checkout))

    def verification(self, ident):
        return self.home / '.finolabs/vibecode/state/verification' / (ident + '.json')

    def test_a_dispatch_run_writes_the_receipt_the_ledger_accepts_with_the_mode_off(self):
        self.store(('a', self.mark('a')), ('b', self.mark('b')))
        ident = self.dispatch(self.repo)
        refused = self.accept(ident, self.repo)
        self.assertNotEqual(refused.returncode, 0)
        code, out, err = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.marked(), ['a', 'b'])
        record = json.loads(self.verification(ident).read_text())
        self.assertEqual((record['id'], record['head'], record['tests'], record['mechanical'], record['criteria']),
                         (ident, self.git('rev-parse', 'HEAD'), 'passed', 'passed', []))
        self.assertEqual(self.verification(ident).stat().st_mode & 0o777, 0o600)
        self.assertIn('verification receipt written for ' + ident, out)
        self.assertFalse(self.receipt().exists())  # the local merge receipt keeps its own opt-in mode
        done = self.accept(ident, self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)

    def read_only(self, folder):
        """A private folder this run cannot write, as the shared sandbox leaves every folder but its own grants."""
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)

    def sandboxed(self, *folders, granted):
        """Inside the shared sandbox these private folders stay 0700 but take no new entry, no removal and no rename;
        only `granted`, a file already there, may be written. Patched in process: no real sandbox is needed."""
        real_open, real_unlink = os.open, os.unlink
        stats = [folder.stat() for folder in folders]

        def denied(dir_fd):
            return dir_fd is not None and any(os.path.samestat(os.fstat(dir_fd), item) for item in stats)

        def sandbox_open(path, flags, mode=0o777, *, dir_fd=None):
            if denied(dir_fd) and path != granted and flags & (os.O_CREAT | os.O_WRONLY | os.O_RDWR):
                raise PermissionError(1, 'Operation not permitted', path)
            return real_open(path, flags, mode, dir_fd=dir_fd)

        def sandbox_unlink(path, *, dir_fd=None):
            if denied(dir_fd):
                raise PermissionError(1, 'Operation not permitted', path)
            return real_unlink(path, dir_fd=dir_fd)

        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch('os.open', sandbox_open))
        stack.enter_context(mock.patch('os.unlink', sandbox_unlink))
        stack.enter_context(mock.patch('os.replace', side_effect=PermissionError(1, 'Operation not permitted')))
        return stack

    def test_a_sandboxed_dispatch_run_with_the_mode_off_reaches_its_checks_and_writes_its_own_receipt(self):
        # Inside the shared sandbox only the dispatch's own receipt file is writable: neither the local receipts
        # folder (the full-run lock) nor the verification folder, where the wrapper made that file before launch.
        self.store(('a', self.mark('a')), ('b', self.mark('b')))
        ident = self.dispatch(self.repo)
        self.lock_path().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        own = self.verification(ident)
        own.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(own, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(fd, b'{"stale": true}')
        os.close(fd)
        with self.sandboxed(self.lock_path().parent, own.parent, granted=own.name):
            code, out, err = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.marked(), ['a', 'b'])
        self.assertIn('verification receipt written for ' + ident, out)
        self.assertEqual(json.loads(own.read_text())['tests'], 'passed')
        self.assertEqual(sorted(item.name for item in own.parent.iterdir()), [own.name])
        self.assertFalse(self.lock_path().exists())
        done = self.accept(ident, self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        # A failed run there empties the receipt in place, which reads as none.
        self.store(('a', self.mark('a', 1)))
        with self.sandboxed(self.lock_path().parent, own.parent, granted=own.name):
            code, out, _ = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 1)
        self.assertEqual(own.read_bytes(), b'')
        self.assertIn('no verification receipt: a check failed', out)

    def test_with_the_mode_on_a_sandboxed_dispatch_run_skips_the_lock_and_the_local_receipt(self):
        # A dispatch run writes only its own verification receipt, so the mode does not put it behind the full-run
        # lock or the local receipts folder, which the shared sandbox leaves read-only.
        self.store(('a', self.mark('a')), receipt=True)
        ident = self.dispatch(self.repo)
        self.lock_path().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        own = self.verification(ident)
        own.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(own, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        with self.sandboxed(self.lock_path().parent, own.parent, granted=own.name):
            code, out, err = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.marked(), ['a'])
        self.assertIn('verification receipt written for ' + ident, out)
        self.assertFalse(self.lock_path().exists())
        self.assertFalse(self.receipt().exists())
        done = self.accept(ident, self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_dispatch_run_in_a_linked_worktree_binds_that_checkout(self):
        self.store(('a', self.mark('a')))
        tree = self.repo.parent / 'task-tree'
        self.git('worktree', 'add', '-q', '-b', 'task', str(tree))
        ident = self.dispatch(tree)
        os.chdir(tree)
        code, out, err = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 0, err)
        self.assertNotEqual(self.accept(ident, self.repo).returncode, 0)  # another checkout of the same repository
        done = self.accept(ident, tree)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_failed_or_dirty_dispatch_run_drops_an_earlier_receipt_and_writes_none(self):
        self.store(('a', self.mark('a')))
        ident = self.dispatch(self.repo)
        self.assertEqual(self.run_cli(self.module(), 'run', '--dispatch', ident)[0], 0)
        self.assertTrue(self.verification(ident).exists())
        (self.repo / 'untracked.txt').write_text('x\n')
        code, out, _ = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 0)
        self.assertFalse(self.verification(ident).exists())
        self.assertIn('no verification receipt: the working tree is not clean', out)
        (self.repo / 'untracked.txt').unlink()
        self.assertEqual(self.run_cli(self.module(), 'run', '--dispatch', ident)[0], 0)
        self.store(('a', self.mark('a', 1)))
        code, out, _ = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 1)
        self.assertFalse(self.verification(ident).exists())
        self.assertIn('no verification receipt: a check failed', out)
        self.assertNotEqual(self.accept(ident, self.repo).returncode, 0)

    def test_a_dispatch_run_with_a_moved_head_writes_no_receipt(self):
        self.store(('a', self.mark('a')))
        ident = self.dispatch(self.repo)
        module = self.module()
        original = module.run_one

        def moving(name, argv, root, *, report=None):
            result = original(name, argv, root, report=report)
            self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com',
                     'commit', '-q', '--allow-empty', '-m', 'Move')
            return result

        module.run_one = moving
        code, out, _ = self.run_cli(module, 'run', '--dispatch', ident)
        self.assertEqual(code, 0)
        self.assertFalse(self.verification(ident).exists())
        self.assertIn('no verification receipt: the head moved during the run', out)

    def test_a_dispatch_run_refuses_a_narrowed_run_or_an_invalid_id_and_runs_nothing(self):
        self.store(('a', self.mark('a')))
        for args in (('--dispatch', 'd20261101-000000-abcd', '--changed'), ('--dispatch', '../x'),
                     ('--dispatch', 'd20261101-000000-ABCD')):
            with self.subTest(args=args):
                code, _, err = self.run_cli(self.module(), 'run', *args)
                self.assertEqual(code, 2)
                self.assertIn('checks: refused:', err)
        self.assertEqual(self.launched(), [])

    def test_a_changed_list_drops_an_earlier_dispatch_receipt_before_refusing(self):
        self.store(('a', self.mark('a')))
        ident = self.dispatch(self.repo)
        self.assertEqual(self.run_cli(self.module(), 'run', '--dispatch', ident)[0], 0)
        self.assertTrue(self.verification(ident).exists())
        listed = self.repo / '.finolabs/vibecode/checks.json'
        listed.write_bytes(listed.read_bytes() + b' ')
        code, _, _ = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 3)
        self.assertFalse(self.verification(ident).exists())
        self.assertNotEqual(self.accept(ident, self.repo).returncode, 0)

    def test_a_receipt_copied_to_another_dispatch_is_refused(self):
        self.store(('a', self.mark('a')))
        first, second = self.dispatch(self.repo), self.dispatch(self.repo)
        self.assertEqual(self.run_cli(self.module(), 'run', '--dispatch', first)[0], 0)
        self.verification(second).write_bytes(self.verification(first).read_bytes())
        os.chmod(self.verification(second), 0o600)
        self.assertNotEqual(self.accept(second, self.repo).returncode, 0)
        self.assertEqual(self.accept(first, self.repo).returncode, 0)

    def test_a_timed_out_dispatch_run_is_no_test_ran_and_acceptance_refuses(self):
        """Throughput C3: heavy_run's wait cap (exit 75) leaves no receipt, so the ledger counts nothing."""
        self.store(('a', self.mark('a', 75)))
        ident = self.dispatch(self.repo)
        code, out, _ = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 1)
        self.assertFalse(self.verification(ident).exists())
        self.assertNotEqual(self.accept(ident, self.repo).returncode, 0)

    def test_acceptance_counts_the_receipt_with_no_coordinator_rerun(self):
        self.store(('a', self.mark('a')))
        ident = self.dispatch(self.repo)
        self.assertEqual(self.run_cli(self.module(), 'run', '--dispatch', ident)[0], 0)
        launched = len(self.launched())
        done = self.accept(ident, self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((len(self.launched()), self.marked()), (launched, ['a']))

    def test_a_receipt_for_an_older_head_is_refused(self):
        self.store(('a', self.mark('a')))
        ident = self.dispatch(self.repo)
        self.assertEqual(self.run_cli(self.module(), 'run', '--dispatch', ident)[0], 0)
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com',
                 'commit', '-q', '--allow-empty', '-m', 'Later')
        self.assertNotEqual(self.accept(ident, self.repo).returncode, 0)

    def test_a_tracked_edit_after_the_pass_refuses_acceptance(self):
        self.store(('a', self.mark('a')))
        ident = self.dispatch(self.repo)
        self.assertEqual(self.run_cli(self.module(), 'run', '--dispatch', ident)[0], 0)
        tracked = self.repo / self.git('ls-files').splitlines()[0]
        tracked.write_text(tracked.read_text() + 'changed\n')
        self.assertNotEqual(self.accept(ident, self.repo).returncode, 0)

    def test_a_dispatch_run_without_an_approved_list_runs_nothing_and_writes_nothing(self):
        ident = self.dispatch(self.repo)
        code, _, _ = self.run_cli(self.module(), 'run', '--dispatch', ident)
        self.assertEqual(code, 2)
        self.assertFalse(self.verification(ident).exists())

    # Light checks: through the heavy-job lock like every other check (docs/specs/release-0.4.0.md, F2)

    def hold_lock(self, hr, label='other job'):
        """Take the machine-wide heavy-job lock in this test's synthetic account and record this process as its
        holder; returns a release function."""
        import fcntl
        fd = hr.open_lock()
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        hr.record(fd, hr.source(label, [sys.executable], 600))
        state = {'fd': fd}

        def release():
            if state['fd'] is not None:
                os.close(state['fd'])
                state['fd'] = None
        self.addCleanup(release)
        return release

    def test_a_light_check_waits_for_a_held_lock_and_reports_the_holder(self):
        self.store(('unit', self.mark('unit')), light=['unit'])
        module = self.module()
        module.HEAVY = SCRIPTS / 'heavy_run.py'  # the real wrapper, run in this process so it sees the test account
        hr = load('heavy_run_for_checks_test', SCRIPTS / 'heavy_run.py')
        release = self.hold_lock(hr)
        self.assertEqual(hr.lock_state(), 'held')
        real, waited = subprocess.run, []

        def launch(argv, **kwargs):
            if argv[:3] == [sys.executable, '-I', str(module.HEAVY)]:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = hr.main(['--poll', '0.05', argv[3], '--wait-seconds', '0.5', *argv[4:]])
                waited.append(err.getvalue())
                return subprocess.CompletedProcess(argv, code)
            return real(argv, **kwargs)

        def attempt():
            # Load and memory gates pass, so only the lock decides; a fixed process age stands in for `ps`.
            with mock.patch.object(hr, 'resource_wait_kind', return_value=(None, None)), \
                    mock.patch.object(hr, 'process_age', return_value=1), \
                    mock.patch.object(hr, 'pause_active', return_value=False), \
                    mock.patch.object(hr.signal, 'signal'), \
                    mock.patch.object(module.subprocess, 'run', side_effect=launch):
                return self.run_cli(module, 'run', '--full')

        code, out, err = attempt()
        self.assertEqual(code, 1, err)
        self.assertEqual(self.marked(), [])  # the light check waited for the lock and never started
        self.assertNotIn('outside the heavy-job lock', out)
        self.assertIn('no test ran: another heavy job holds the lock; light run beside a heavy job needs a valid heavy '
                      'holder record (holder: other job', waited[0])
        self.assertIn('check unit failed with exit code 75', out)
        release()
        code, out, err = attempt()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.marked(), ['unit'])
        self.assertEqual(len(waited), 2)

    def test_every_check_goes_through_heavy_run_light_ones_included(self):
        self.store(('unit', self.mark('unit')), ('e2e', self.mark('e2e')), ('more', self.mark('more')),
                   light=['unit', 'more'])
        module = self.module()
        code, out, err = self.run_cli(module, 'run')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.marked(), ['unit', 'e2e', 'more'])
        self.assertEqual([args[:4] for args in self.launched()],
                         [['run', '--label', 'check ' + name, '--'] for name in ('unit', 'e2e', 'more')])
        _, shown, _ = self.run_cli(module, 'show')
        self.assertIn('(light)', shown.split('unit = ')[1].splitlines()[0])
        self.assertNotIn('(light)', shown.split('e2e = ')[1].splitlines()[0])

    def test_one_dispatch_run_launches_each_check_once_under_the_lock_and_acceptance_launches_none(self):
        held = Path(self.temp.name) / 'held.py'
        held.write_text(HELD % str(SCRIPTS))
        log = Path(self.temp.name) / 'launches.log'
        argv = {name: [sys.executable, '-I', str(held), str(log), 'check ' + name] for name in ('a', 'b')}
        self.store(*argv.items(), light=['a'])
        # heavy_run.py decides the admission from the heavy patterns, so the heavy check's command is named heavy there.
        self.host.write_text('# Host\n\n## Heavy jobs\n- Heavy command: %s\n' % shlex.join(argv['b']))
        wrapper = Path(self.temp.name) / 'gates_open_heavy_run.py'
        wrapper.write_text(GATES_OPEN % str(SCRIPTS))
        launches = lambda: log.read_text().splitlines() if log.exists() else []
        module = self.module()
        module.HEAVY = wrapper
        first, second = self.dispatch(self.repo), self.dispatch(self.repo)
        for ident in (first, second):
            code, out, err = self.run_cli(module, 'run', '--dispatch', ident)
            self.assertEqual(code, 0, out + err)
        self.assertIn('check a: passed per the heavy_run.py pass record.', out)
        self.assertIn('check b: passed per the heavy_run.py pass record.', out)
        # The first dispatch launches both checks under the lock. The second reuses both passes.
        names, kinds = zip(*(line.rsplit(' ', 1) for line in launches()))
        self.assertEqual(names, ('check a', 'check b'))
        self.assertEqual(kinds[1], 'exclusive')
        self.assertIn(kinds[0], {'light', 'exclusive'})
        done = self.accept(first, self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.commit_empty('Move after the run')
        self.assertNotEqual(self.accept(second, self.repo).returncode, 0)  # the receipt names an older head
        self.assertEqual(len(launches()), 2)  # acceptance launched no check

    def commit_empty(self, message):
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com', 'commit', '-q',
                 '--allow-empty', '-m', message)

    def test_every_launch_uses_the_allowlisted_environment(self):
        self.store(('a', self.mark('a')), ('b', self.mark('b')), light=['b'])
        module = self.module()
        seen = []
        real = subprocess.Popen

        def spy(argv, **kwargs):
            if argv[:3] == [sys.executable, '-I', str(module.HEAVY)]:
                seen.append(sorted(kwargs.get('env', {'<inherited>': ''})))
                self.assertNotIn('shell', kwargs)
            return real(argv, **kwargs)

        with mock.patch.dict(os.environ, {**self.env, 'SYNTHETIC_SECRET_TOKEN': 'not-real'}, clear=True), \
                mock.patch.object(module.subprocess, 'Popen', side_effect=spy):
            self.assertEqual(self.run_cli(module, 'run')[0], 0)
        self.assertEqual(len(seen), 2)
        for names in seen:
            self.assertNotIn('SYNTHETIC_SECRET_TOKEN', names)
            self.assertNotIn('<inherited>', names)

# The child records only the one permitted metrics literal and booleans, never an environment value (PR 425).
ENV_NAMES = ("import json, os, sys\nopen(sys.argv[1], 'w').write(json.dumps({"
             "'metrics_off': os.environ.get('FNL_METRICS') == 'off', 'metrics_set': 'FNL_METRICS' in os.environ, "
             "'state_dir_set': 'FNL_STATE_DIR' in os.environ}))\n")


class MetricsOffSwitchTest(unittest.TestCase):
    """Launchers keep the off switch (docs/specs/dashboard-metrics.md): a heavy_run.py started through checks.py or
    run_env.py with the caller's metrics off writes no ticket and no heavy_job event, and never sees the override."""

    setUp = ChecksRunTest.setUp
    git, commit, code, store, store_file, run_cli, module = (
        ChecksRunTest.git, ChecksRunTest.commit, ChecksRunTest.code, ChecksRunTest.store, ChecksRunTest.store_file,
        ChecksRunTest.run_cli, ChecksRunTest.module)

    def prepare(self):
        load('fnl_metrics_for_checks', SCRIPTS / 'fnl_metrics.py').write_consent(90)
        self.state = self.home / '.finolabs/vibecode/state'
        self.tickets = self.home / '.finolabs/vibecode/heavy-waiting'
        self.names = Path(self.temp.name) / 'env-names.json'
        (self.repo / 'envnames.py').write_text(ENV_NAMES)
        self.wrapper = Path(self.temp.name) / 'fixture_heavy.py'
        self.wrapper.write_text(
            f'import sys\nsys.path.insert(0, {str(SCRIPTS)!r})\nimport heavy_run as h\n'
            'h.memory_gates_available = lambda: False\nh.read_load = lambda: 1.0\nh.read_free_gb = lambda: 8.0\n'
            'sys.exit(h.main())\n')
        self.override = Path(self.temp.name).resolve() / 'override-state'

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.state.iterdir() if p.is_file()}

    def heavy_events(self):
        return [line for path in self.state.glob('events-*.jsonl') for line in path.read_text().splitlines()
                if '"heavy_job"' in line]

    def through_checks(self, caller):
        self.store(('e2e', [sys.executable, 'envnames.py', str(self.names)]))
        module = self.module()
        module.HEAVY = self.wrapper
        with mock.patch.dict(os.environ, caller):
            code, out, err = self.run_cli(module, 'run')
        self.assertEqual(code, 0, out + err)

    def through_run_env(self, caller):
        done = subprocess.run([sys.executable, '-I', str(SCRIPTS / 'run_env.py'), '--', sys.executable, '-I',
                               str(self.wrapper), 'run', '--', sys.executable, 'envnames.py', str(self.names)],
                              cwd=self.repo, env={**self.env, **caller}, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)

    def assert_child_off(self):
        seen = json.loads(self.names.read_text())
        self.assertEqual(seen, {'metrics_off': True, 'metrics_set': True, 'state_dir_set': False})

    def test_a_consented_launch_without_the_switch_records_the_job(self):
        self.prepare()
        self.through_checks({})
        self.assertEqual(len(self.heavy_events()), 1)
        self.assertEqual(json.loads(self.names.read_text()),
                         {'metrics_off': False, 'metrics_set': False, 'state_dir_set': False})

    def test_the_off_switch_reaches_heavy_run_through_both_launchers(self):
        self.prepare()
        for launcher in (self.through_checks, self.through_run_env):
            for caller in ({'FNL_METRICS': 'off'}, {'FNL_STATE_DIR': str(self.override)}, {'FNL_STATE_DIR': ''}):
                with self.subTest(launcher=launcher.__name__, caller=caller):
                    before = self.snapshot()
                    self.names.unlink(missing_ok=True)
                    launcher(caller)
                    self.assert_child_off()
                    self.assertEqual(self.snapshot(), before)
                    self.assertEqual(self.heavy_events(), [])
                    self.assertFalse(self.tickets.exists())
                    self.assertFalse(self.override.exists())


def run_record(identifier, workflow, event, started, updated, **extra):
    record = {'databaseId': identifier, 'event': event, 'headBranch': 'feature', 'conclusion': 'success',
              'createdAt': started, 'updatedAt': updated, 'startedAt': started, 'workflowName': workflow}
    record.update(extra)
    return record


RUNS = [
    run_record(1, 'CI', 'pull_request', '2026-11-01T10:00:00Z', '2026-11-01T10:04:10Z'),  # 5 minutes
    run_record(2, 'CI', 'push', '2026-11-01T11:00:00Z', '2026-11-01T11:02:00Z'),  # exactly 2 minutes
    run_record(3, 'Docs', 'pull_request', '2026-11-02T09:00:00Z', '2026-11-02T09:00:01Z'),  # 1 minute
    run_record(4, 'CI', 'pull_request', '2026-11-03T10:00:00.250Z', '2026-11-03T10:09:30Z'),  # 10 minutes
]
FILES = {'1': ['README.md', 'docs/guide.md'], '2': ['src/app.py', 'README.md'], '3': ['LICENSE', 'docs/x/y.png']}


class UsageTest(unittest.TestCase):
    """checks.py usage: minutes from a run list the agent produced; no network call and no process."""

    def setUp(self):
        # Keep synthetic Git config and hooks in the run's temporary area.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()

    def write(self, name, value):
        path = self.base / name
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return str(path)

    def usage(self, *args):
        self.assertTrue(SCRIPT.is_file(), 'checks.py is missing')
        module = load('checks_usage_test', SCRIPT)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch('subprocess.run', side_effect=AssertionError('process started')), \
                mock.patch('subprocess.Popen', side_effect=AssertionError('process started')), \
                mock.patch('socket.socket', side_effect=AssertionError('network call')):
            code = module.main(['usage', *args])
        return code, out.getvalue(), err.getvalue()

    def test_large_usage_keeps_totals_and_full_workflow_counts(self):
        runs = [run_record(i + 1, f"Synthetic workflow {i:03d} for fixture", "push",
                           "2026-01-01T00:00:00Z", "2026-01-01T00:01:00Z") for i in range(120)]
        source = self.write("runs.json", runs)
        code, out, err = self.usage("--from", source)
        self.assertLessEqual(len((out + err).encode()), 4096)
        self.assertTrue(out.startswith("runs: 120\nminutes: 120"))
        self.assertTrue(out.rstrip().endswith("use --full."))
        full_code, full, full_err = self.usage("--from", source, "--full")
        self.assertEqual((full_code, full_err), (code, err))
        self.assertEqual(full.count("Synthetic workflow"), 120)

    def test_a_run_with_no_workflow_name_is_counted_under_a_label(self):
        runs = [*RUNS, run_record(5, '', 'push', '2026-11-04T10:00:00Z', '2026-11-04T10:03:00Z')]
        code, out, err = self.usage('--from', self.write('runs.json', runs))
        self.assertEqual(code, 0, err)
        self.assertIn('runs: 5', out)
        self.assertIn('minutes: 21', out)
        self.assertIn('(unnamed workflow)', out)

    def test_ambiguous_changed_path_keys_are_malformed(self):
        runs = self.write('runs.json', RUNS)
        for name, text in (('duplicate', '{"1":["src/app.py"],"1":["README.md"]}'),
                           ('non-canonical', '{"1":["src/app.py"],"01":["README.md"]}')):
            with self.subTest(name):
                code, out, _ = self.usage('--from', runs, '--files-from', self.write('paths.json', text))
                self.assertEqual(code, 3)
                self.assertEqual(out, '')

    def test_totals_round_each_run_up_and_split_by_workflow_and_event(self):
        code, out, err = self.usage('--from', self.write('runs.json', RUNS))
        self.assertEqual(code, 0, err)
        self.assertIn('runs: 4', out)
        self.assertIn('minutes: 18', out)
        self.assertIn('  CI: 17', out)
        self.assertIn('  Docs: 1', out)
        self.assertIn('  pull_request: 16', out)
        self.assertIn('  push: 2', out)
        self.assertNotIn('document-only', out)
        self.assertNotIn('days left', out)

    def test_document_only_share_follows_the_paths_ignore_rule(self):
        code, out, err = self.usage('--from', self.write('runs.json', RUNS),
                                    '--files-from', self.write('files.json', FILES))
        self.assertEqual(code, 0, err)
        # Runs 1 and 3 changed documents only (6 of 18 minutes); run 2 touched code; run 4 has no paths listed.
        self.assertIn('document-only: 2 runs, 6 minutes (33% of minutes)', out)
        self.assertIn('1 run without changed paths', out)

    def test_document_rule_matches_the_workflow_paths_ignore(self):
        module = load('checks_usage_rule', SCRIPT)
        for paths, expected in ((['README.md'], True), (['a/b/c.md'], True), (['docs/a/b.py'], True),
                                (['LICENSE'], True), (['sub/LICENSE'], False), (['README.MD'], False),
                                (['docsx/a.md', 'x.py'], False), ([], False), (['src/docs/a.py'], False)):
            with self.subTest(paths=paths):
                self.assertEqual(module.cl.document_only(paths), expected)

    def test_limit_prints_days_left_at_the_observed_rate(self):
        code, out, err = self.usage('--from', self.write('runs.json', RUNS), '--limit-minutes', '2000')
        self.assertEqual(code, 0, err)
        # The runs span 2026-11-01T10:00 to 2026-11-03T10:09:30, about 2 days: 9 minutes a day, 1982 left.
        self.assertIn('limit: 2000 minutes, 1982 left', out)
        self.assertIn('days left', out)
        code, out, _ = self.usage('--from', self.write('runs.json', RUNS), '--limit-minutes', '10')
        self.assertEqual(code, 0)
        self.assertIn('limit reached', out)

    def test_malformed_input_exits_3_with_one_line(self):
        bad = [
            '{"not": "a list"}', 'not json', json.dumps([{'databaseId': 1}]),
            json.dumps([run_record(1, 'CI', 'push', '2026-11-01 10:00:00', '2026-11-01T10:01:00Z')]),
            json.dumps([run_record(1, 'CI', 'push', '2026-11-01T10:00:00+07:00', '2026-11-01T10:01:00Z')]),
            json.dumps([run_record(1, 'CI', 'push', '2026-11-01T10:05:00Z', '2026-11-01T10:01:00Z')]),
            json.dumps([run_record(True, 'CI', 'push', '2026-11-01T10:00:00Z', '2026-11-01T10:01:00Z')]),
            json.dumps([RUNS[0], RUNS[0]]),
            json.dumps([run_record(1, 'CI', 'push', '2026-11-01T10:00:00Z', '2026-11-01T10:01:00Z', extra=1)]),
            json.dumps([run_record(1, 'CI', 'push', '2026-13-01T10:00:00Z', '2026-11-01T10:01:00Z')]),
        ]
        for index, text in enumerate(bad):
            with self.subTest(text=text[:60]):
                code, out, err = self.usage('--from', self.write(f'bad{index}.json', text))
                self.assertEqual(code, 3)
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertEqual(out, '')
        code, _, err = self.usage('--from', self.write('runs.json', RUNS),
                                  '--files-from', self.write('files.json', {'1': 'README.md'}))
        self.assertEqual(code, 3)

    def test_input_is_capped_in_size_and_runs(self):
        many = [run_record(n, 'CI', 'push', '2026-11-01T10:00:00Z', '2026-11-01T10:01:00Z') for n in range(5001)]
        self.assertEqual(self.usage('--from', self.write('many.json', many))[0], 3)
        self.assertEqual(self.usage('--from', self.write('many.json', many[:5000]))[0], 0)
        self.assertEqual(self.usage('--from', self.write('big.json', ' ' * (5 * 1024 * 1024 + 1) + '[]'))[0], 3)

    def test_empty_list_and_missing_file(self):
        code, out, _ = self.usage('--from', self.write('none.json', []))
        self.assertEqual(code, 0)
        self.assertIn('runs: 0', out)
        self.assertEqual(self.usage('--from', str(self.base / 'missing.json'))[0], 2)


if __name__ == '__main__':
    unittest.main()
