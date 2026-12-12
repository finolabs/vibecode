"""Parallel modules in a light `heavy_run.py run --batch`, and the light tier's start without the memory window."""
import fcntl
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
import time
from unittest import mock

from tests.test_heavy_run import HeavyRunBase, SCRIPTS, heavy

HEAD = 'import os, signal, subprocess, sys, time, unittest\nfrom pathlib import Path\nHERE = Path(%r)\n'
WAIT = ('def wait(name):\n    for _ in range(500):\n        if (HERE / name).exists():\n            return True\n'
        '        time.sleep(0.02)\n    return False\n')


class ParallelBatchTest(HeavyRunBase):
    """Real extra workers with injected readings; modules signal each other through files, never by timing."""

    def setUp(self):
        super().setUp()
        self.classify = lambda argv: False
        self.folder = Path(tempfile.mkdtemp(dir=self.home))
        here = os.getcwd()
        os.chdir(self.folder)
        self.addCleanup(os.chdir, here)
        pre = ('import sys, pwd, types; sys.path.insert(0, %r); '
               'pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_dir=%r); import heavy_run as h; '
               'h.read_load = lambda: 1.0; h.read_free_gb = lambda: 8.0; h.read_pressure = lambda: "normal"; '
               'h.read_swapout_bytes = lambda: 0; h.memory_gates_available = lambda: True; '
               'h.heavy_command = lambda argv: False; sys.exit(h.main(sys.argv[1:]))' % (str(SCRIPTS), str(self.home)))
        self.launched = []

        def launch(options):
            self.launched.append(options)
            return [sys.executable, '-c', pre, *options]
        patch = mock.patch.object(heavy, 'share_launch', launch)
        patch.start()
        self.addCleanup(patch.stop)
        self.kept = []
        keep = mock.patch.object(heavy, 'keep_batch', lambda *args: self.kept.append(args) or 'x')
        keep.start()
        self.addCleanup(keep.stop)

    def module(self, name, body, extra=''):
        (self.folder / (name + '.py')).write_text(
            HEAD % str(self.folder) + WAIT + extra + 'class T(unittest.TestCase):\n    def test_a(self):\n        ' + body + '\n')

    def pair(self):
        for mine, other in (('one', 'two'), ('two', 'one')):
            self.module('par_' + mine, '(HERE / %r).touch(); self.assertTrue(wait(%r))' % (mine, other))

    def batch(self, *modules, options=()):
        return self.run_cli('run', '--label', 'batch', '--batch', *options, '--', sys.executable, '-m', 'unittest', *modules)

    def take(self, name, mode=fcntl.LOCK_EX):
        fd = os.open(self.root / name, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
        self.addCleanup(os.close, fd)

    def names(self):
        return [(row['name'], row['result']) for row in self.kept[0][2]]

    def test_independent_modules_run_at_the_same_time_and_one_receipt_keeps_the_given_order(self):
        self.pair()
        self.module('par_fail', 'self.fail("no")')
        code, out, _ = self.batch('par_one', 'par_two', 'par_fail')
        self.assertEqual(code, 1)
        self.assertIn('=== batch: 3 modules, 2 OK, 1 FAILED, 0 TIMEOUT, 0 NOT RUN; tests ran 3, failures 1', out)
        self.assertEqual(self.names(), [('par_one', 'passed'), ('par_two', 'passed'), ('par_fail', 'failed')])
        self.assertIn(b'AssertionError: no', self.kept[0][3][2][1])
        self.assertEqual(len(self.kept), 1)

    def test_one_job_runs_the_modules_one_at_a_time(self):
        self.module('par_one', 'self.assertFalse((HERE / "two").exists())')
        self.module('par_two', '(HERE / "two").touch()')
        self.assertEqual(self.batch('par_one', 'par_two', options=('--jobs', '1'))[0], 0)
        self.assertEqual(self.launched, [])

    def test_jobs_never_exceed_the_light_slots(self):
        for index in range(5):
            self.module('par_%d' % index, 'pass')
        self.assertEqual(self.batch(*('par_%d' % n for n in range(5)), options=('--jobs', '9'))[0], 0)
        self.assertEqual(len(self.launched), heavy.limits()['light_slots'] - 1)

    def test_a_worker_without_a_free_slot_leaves_its_modules_to_the_first(self):
        self.take('heavy.lock', fcntl.LOCK_SH)
        self.take('light-2.lock')
        self.take('light-3.lock')
        self.module('par_one', 'pass')
        self.module('par_two', 'pass')
        with mock.patch.object(heavy, 'SHARE_WAIT_SECONDS', 0.2):
            code, out, _ = self.batch('par_one', 'par_two')
        self.assertEqual((code, len(self.launched)), (0, 1))
        self.assertIn('=== par_two rc=0', out)
        self.assertEqual(self.names(), [('par_one', 'passed'), ('par_two', 'passed')])

    def test_modules_kept_together_share_one_worker_in_the_given_order(self):
        self.module('par_seed', '(HERE / "seed").touch()')
        self.module('par_use', 'self.assertTrue((HERE / "seed").exists())')
        self.module('par_free', 'pass')
        code, _, _ = self.batch('par_use', 'par_free', 'par_seed', options=('--together', 'par_seed,par_use'))
        self.assertEqual(code, 0)
        self.assertEqual(self.launched[0][self.launched[0].index('unittest') + 1:], ['par_free'])
        self.assertEqual([name for name, _ in self.names()], ['par_use', 'par_free', 'par_seed'])

    def test_bad_groups_and_job_numbers_are_refused_before_a_start(self):
        for options in (('--together', 'par_one'), ('--together', 'par_one,par_none'), ('--jobs', '0'), ('--jobs', 'x'),
                        ('--together', 'par_one,par_two', '--together', 'par_two,par_three')):
            with self.subTest(options=options):
                self.assertEqual(self.batch('par_one', 'par_two', 'par_three', options=options)[0], 2)
        self.assertEqual(self.run_cli('run', '--jobs', '2', '--', 'true')[0], 2)

    def test_a_heavy_batch_stays_one_at_a_time(self):
        self.classify = lambda argv: True
        self.module('par_one', 'pass')
        self.module('par_two', 'pass')
        code, _, err = self.batch('par_one', 'par_two', options=('--jobs', '3'))
        self.assertEqual((code, self.launched), (0, []))
        self.assertIn('a heavy batch runs one module at a time', err)

    def test_a_signal_stops_every_worker_and_nothing_is_left_running(self):
        for name in ('one', 'two'):
            self.module('par_' + name, '(HERE / (%r + str(os.getpid()))).touch(); time.sleep(60)' % name)

        def interrupt():
            for _ in range(500):
                if len(list(self.folder.glob('one[0-9]*')) + list(self.folder.glob('two[0-9]*'))) == 2:
                    break
                time.sleep(0.02)
            os.kill(os.getpid(), signal.SIGTERM)
        thread = threading.Thread(target=interrupt)
        thread.start()
        code, _, _ = self.batch('par_one', 'par_two')
        thread.join()
        self.assertEqual(code, 128 + signal.SIGTERM)
        started = [int(path.name[3:]) for path in self.folder.glob('[ot]*[0-9]')]
        self.assertEqual(len(started), 2)
        for pid in started:
            self.assertFalse(heavy.group_alive(pid))

    def test_a_worker_that_dies_without_its_results_fails_the_batch(self):
        self.module('par_one', 'pass')
        self.module('par_two', 'pass')
        with mock.patch.object(heavy, 'share_launch', lambda options: [sys.executable, '-c', 'raise SystemExit(3)']):
            code, out, _ = self.batch('par_one', 'par_two')
        self.assertEqual(code, 1)
        self.assertEqual(self.names(), [('par_one', 'passed'), ('par_two', 'not-run')])
        self.assertIn('stopped: a parallel worker ended without its results', out)

    def test_a_missing_baseline_is_built_before_any_module_runs_in_parallel(self):
        with mock.patch.object(heavy, 'batch_jobs', side_effect=AssertionError('asked for workers')), \
                mock.patch('test_summary.merge_base', lambda *_: 'a' * 40), \
                mock.patch('test_summary.checkout_code', lambda *_: 'b' * 8), \
                mock.patch('test_summary.load_baseline', lambda *_: {}), \
                mock.patch('test_summary.add_baseline_worktree', side_effect=OSError), \
                mock.patch.object(heavy, 'batch_root', lambda: str(self.folder)), \
                mock.patch.object(heavy, 'worktree_state', lambda: ('c' * 40, True)):
            self.module('par_one', 'pass')
            self.module('par_two', 'pass')
            self.assertEqual(self.batch('par_one', 'par_two', options=('--baseline', 'main'))[0], 0)


class LightStartTest(HeavyRunBase):
    def reading(self, unit_test):
        return heavy.MemoryWatch(unit_test=unit_test).reason(
            {**heavy.DEFAULTS, 'memory_window_seconds': 60, 'memory_gb': 0.5}, free=self.free)

    def test_a_unit_test_starts_at_once_at_normal_pressure(self):
        self.assertIsNone(self.reading(True))

    def test_the_window_stays_for_heavy_jobs_and_for_any_other_pressure(self):
        self.assertIn('of 60 s', self.reading(False))
        for level in ('warning', None):
            self.pressure = level
            self.assertIsNotNone(self.reading(True))
        self.pressure, self.free = 'normal', 0.1
        self.assertIsNotNone(self.reading(True))
