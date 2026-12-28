"""Parallel modules in a light `heavy_run.py run --batch`, and the light tier's start without the memory window."""
from contextlib import closing
import fcntl
import os
from pathlib import Path
import select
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
               'h.os.cpu_count = lambda: None; '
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

    def test_a_module_stopped_in_an_extra_worker_reports_the_limit_that_was_set(self):
        self.module('par_quick', 'pass')
        self.module('par_slow', 'time.sleep(60)')
        launch = heavy.share_launch
        slow = ('h.LIGHT_MINUTES = 0.02; real = h.supervise; '
                'h.supervise = lambda *args: (real(*args), h.time.sleep(1.5))[0]; sys.exit(')

        def slow_worker(options):
            command = launch(options)
            return [*command[:2], command[2].replace('sys.exit(', slow), *command[3:]]
        with mock.patch.object(heavy, 'LIGHT_MINUTES', 0.02), mock.patch.object(heavy, 'share_launch', slow_worker):
            for options, named in ((('--max-seconds', '0.6'), 0), ((), 1)):
                with self.subTest(options=options):
                    self.launched.clear()
                    _, out, err = self.batch('par_quick', 'par_slow', options=('--jobs', '2', *options))
                    self.assertEqual(len(self.launched), 1)
                    self.assertIn('=== batch: 2 modules, 1 OK, 0 FAILED, 1 TIMEOUT, 0 NOT RUN', out)
                    self.assertEqual(err.count('a light run that gives no time; --max-minutes-each sets'), named)
                    self.assertEqual(out.count('; stopped: the batch reached its maximum run time'), 1 - named)

    def start_heavy_waiter(self):
        first = self.folder / 'first'
        waiting = self.folder / 'waiting'
        ran = self.folder / 'heavy'
        setup = ('import time; from pathlib import Path\n'
                 'for _ in range(500):\n'
                 '    if Path(%r).exists():\n'
                 '        break\n'
                 '    time.sleep(0.02)\n'
                 'else:\n'
                 '    raise SystemExit("the first module did not start")\n'
                 'announce = h.announce_waiting\n'
                 'def waiting(intent, until):\n'
                 '    announce(intent, until)\n'
                 '    Path(%r).touch()\n'
                 'h.announce_waiting = waiting\n' % (str(first), str(waiting)))
        # The test process plays the batch wrapper in-process. Model the waiter as a sibling of that wrapper.
        setup += ('ancestors = h.ancestor_links\n'
                  f'h.ancestor_links = lambda: ((pid, group) for pid, group in ancestors() if pid != {os.getpid()})\n')
        return self.spawn('run', '--wait-seconds', '10', '--', sys.executable, '-c',
                          'from pathlib import Path; Path(%r).touch()' % str(ran), wait_held=False, setup=setup)

    def test_a_waiting_heavy_job_runs_before_the_next_light_module(self):
        self.module('par_one', '(HERE / "first").touch(); self.assertTrue(wait("waiting"))')
        self.module('par_two', 'self.assertTrue((HERE / "heavy").exists())')
        waiter = self.start_heavy_waiter()
        take_slot = heavy.take_slot

        def readmit_after_exit(*args):
            # The next slot attempt must see the exited wrapper before its caller reaps it.
            if (self.folder / 'first').exists():
                if sys.platform == 'darwin':
                    with closing(select.kqueue()) as queue:
                        watch = select.kevent(waiter.pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD,
                                              fflags=select.KQ_NOTE_EXIT)
                        try:
                            queue.control([watch], 0, 0)
                        except ProcessLookupError:
                            pass  # the wrapper already exited
                        else:
                            self.assertTrue(queue.control(None, 1, 10), 'the heavy wrapper did not exit')
                else:
                    os.waitid(os.P_PID, waiter.pid, os.WEXITED | os.WNOWAIT)
                os.kill(waiter.pid, 0)  # the exited PID still exists
                self.assertTrue((self.folder / 'heavy').exists())
                result = take_slot(*args)
                self.assertIsNotNone(result[2], result[0])
                return result
            return take_slot(*args)

        with mock.patch.object(heavy, 'take_slot', readmit_after_exit):
            code, out, _ = self.batch('par_one', 'par_two', options=('--jobs', '1', '--wait-seconds', '10'))
        self.assertEqual(waiter.wait(timeout=10), 0)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names(), [('par_one', 'passed'), ('par_two', 'passed')])

    def test_an_extra_worker_yields_and_hands_its_remaining_module_back(self):
        self.module('par_first', 'self.assertTrue(wait("extra")); (HERE / "first").touch(); '
                    'self.assertTrue(wait("waiting"))')
        self.module('par_extra', '(HERE / "extra").touch(); self.assertTrue(wait("waiting"))')
        for name in ('par_second', 'par_returned'):
            self.module(name, 'self.assertTrue((HERE / "heavy").exists())')
        waiter = self.start_heavy_waiter()
        modules = ('par_first', 'par_extra', 'par_second', 'par_returned')
        with mock.patch.object(heavy, 'supervise', wraps=heavy.supervise) as local:
            code, out, _ = self.batch(*modules, options=('--jobs', '2', '--wait-seconds', '10'))
        self.assertEqual(waiter.wait(timeout=10), 0)
        self.assertEqual(code, 0, out)
        self.assertEqual(local.call_count, 3)  # the first worker ran its two modules and the returned one
        self.assertEqual(self.names(), [(module, 'passed') for module in modules])

    def blocked_readmission(self, interrupt, *, mark, options=(), initial_wait=lambda: None):
        self.module('par_one', 'pass')
        self.module('par_two', 'self.fail("started while a heavy job was waiting")')
        intent = heavy.open_lock(heavy.INTENT_NAME)
        attempts = []
        supervise, take_slot = heavy.supervise, heavy.take_slot

        def register(*args):
            result = supervise(*args)
            if mark:
                self.assertTrue(heavy.mark_pending(intent))  # a waiter has written its mark but has yet to flock
            else:
                fcntl.flock(intent, fcntl.LOCK_SH | fcntl.LOCK_NB)  # the lock is enough if a mark could not be written
            return result

        def attempt(*args):
            attempts.append(1)
            if len(attempts) == 1:
                initial_wait()
                return take_slot(*args)
            self.assertFalse(heavy.slot_held(1))
            lock = heavy.open_lock()
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(lock)
            result = take_slot(*args)
            self.assertEqual(result, ('a heavy job is waiting for the lock', 'lock', None))
            interrupt()
            return result

        try:
            with mock.patch.object(heavy, 'supervise', register), mock.patch.object(heavy, 'take_slot', attempt):
                code, out, _ = self.batch('par_one', 'par_two', options=('--jobs', '1', *options))
        finally:
            os.close(intent)
        self.assertEqual(len(attempts), 2)
        self.assertIn('=== par_two NOT RUN', out)
        self.assertEqual(self.names(), [('par_one', 'passed'), ('par_two', 'not-run')])
        self.assertFalse(heavy.slot_held(1))
        return code, out

    def test_the_wait_budget_can_end_after_releasing_a_light_slot(self):
        monotonic, elapsed = time.monotonic, [0]

        def advance(seconds):
            elapsed[0] += seconds

        with mock.patch.object(heavy.time, 'monotonic', lambda: monotonic() + elapsed[0]):
            code, out = self.blocked_readmission(lambda: advance(3), mark=True, options=('--wait-seconds', '10'),
                                                initial_wait=lambda: advance(8))
        self.assertEqual(code, 1)
        self.assertIn('stopped: the wait cap ended before the next module: a heavy job is waiting for the lock', out)

    def test_the_batch_time_limit_applies_while_queued_again(self):
        monotonic, elapsed = time.monotonic, [0]

        def expire():
            elapsed[0] = 20

        with mock.patch.object(heavy.time, 'monotonic', lambda: monotonic() + elapsed[0]):
            code, out = self.blocked_readmission(expire, mark=True, options=('--max-minutes', '0.25'))
        self.assertEqual(code, 1)
        self.assertIn('stopped: the batch reached its maximum run time', out)

    def test_a_signal_while_queued_again_stops_the_batch(self):
        previous = signal.getsignal(signal.SIGTERM)
        code, out = self.blocked_readmission(lambda: signal.raise_signal(signal.SIGTERM), mark=False)
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertIn('stopped: a signal stopped the batch', out)
        self.assertEqual(signal.getsignal(signal.SIGTERM), previous)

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
