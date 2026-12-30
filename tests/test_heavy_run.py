"""The heavy-job wrapper keeps one protected job per machine; every case uses synthetic readings and short commands."""
import contextlib
import io
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills' / 'delegate' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import heavy_run as heavy

HEAVY_COMMAND = heavy.heavy_command
READ_PRESSURE = heavy.read_pressure


def quiet(err):
    """stderr without the queue reports that any wait prints at once (review-merge-throughput C2), the memory window's
    first poll included."""
    return ''.join(line for line in err.splitlines(True) if not line.startswith('heavy_run: waiting on '))


class HeavyRunBase(unittest.TestCase):
    track_passes = False

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = account(self, Path(temporary.name) / 'home')
        self.root = self.home / '.finolabs' / 'vibecode'
        self.root.mkdir(parents=True, mode=0o700)
        patch = mock.patch.dict(os.environ, {'PATH': os.environ.get('PATH', '')}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        cores = mock.patch.object(heavy.os, 'cpu_count', return_value=None)
        cores.start()
        self.addCleanup(cores.stop)
        # Lock and resource fixtures exercise child launches, often with a patched Popen.
        # PassRecordTest exercises the real Git probes in its own temporary checkout.
        if not self.track_passes:
            lookup = mock.patch.object(heavy.pass_records, 'pass_checkout', return_value=None)
            lookup.start()
            self.addCleanup(lookup.stop)
        self.load = 1.0
        self.free = 8.0
        self.pressure = 'normal'
        self.swapped = 0
        for name, value in (('read_load', lambda: self.load), ('read_free_gb', lambda: self.free),
                            ('read_pressure', lambda: self.pressure), ('read_swapout_bytes', lambda: self.swapped),
                            ('memory_gates_available', lambda: True)):
            patcher = mock.patch.object(heavy, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        window = mock.patch.dict(heavy.DEFAULTS, {'memory_window_seconds': 0.01})
        window.start()
        self.addCleanup(window.stop)
        # The cases below test the exclusive path; LightSlotTest drives the light path and the real classification.
        self.classify = lambda argv: True
        classify = mock.patch.object(heavy, 'heavy_command', lambda argv: self.classify(argv))
        classify.start()
        self.addCleanup(classify.stop)

    def test_limits_from_settings_keep_legacy_unit_test_defaults(self):
        from tests.settings_e2a_fixture import stored_settings
        (self.root / "host.md").write_text("## Heavy jobs\n- Load limit: 20\n- Unit test memory minimum GB: 1\n")
        with stored_settings(self.root, heavy_jobs={"limits": {"load": 31.5, "wait_minutes": 12}}):
            actual = heavy.limits()
            self.assertEqual((actual["load"], actual["wait_minutes"]), (31.5, 12.0))
            self.assertEqual(actual["unit_test_memory_gb"], 1.5)

    def run_cli(self, *argv, poll='0.02'):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = heavy.main(['--poll', poll, *argv])
        return code, out.getvalue(), err.getvalue()

    def lock_path(self):
        return self.root / 'heavy.lock'

    def wait_for(self, condition, description, *, timeout=10):
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() >= deadline:
                self.fail(description() if callable(description) else description)
            time.sleep(0.01)

    def holder_record(self):
        """The lock's record once it is whole: a wrapper first writes a `starting` mark, which is no JSON."""
        found = []

        def published():
            with contextlib.suppress(ValueError):
                found.append(json.loads(self.lock_path().read_text()))
            return found

        self.wait_for(published, 'holder record not published')
        return found[0]

    def spawn(self, *cli, wait_held=True, cwd=None, extra_env=None, light=False, setup='', stderr=None):
        """A real second process running the wrapper, as another repository's agent would; `setup` is extra code
        run before it."""
        pre = ('import sys, pwd, types; sys.path.insert(0, %r); '
               'pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_dir=%r); import heavy_run as h; '
               'h.read_load = lambda: 1.0; h.read_free_gb = lambda: 8.0; h.read_pressure = lambda: "normal"; '
               'h.read_swapout_bytes = lambda: 0; h.os.cpu_count = lambda: None; '
               'h.DEFAULTS["memory_window_seconds"] = 0.01; '
               'h.heavy_command = lambda argv: %r; '
               % (str(SCRIPTS), str(self.home), not light))
        code = pre + setup + 'sys.exit(h.main(%r))' % (['--poll', '0.02', *cli],)
        child = subprocess.Popen([sys.executable, '-c', code], cwd=cwd, stderr=stderr,
                                 env={'PATH': os.defpath, **(extra_env or {})})
        self.addCleanup(self.stop, child)
        for _ in range(150 if wait_held else 0):
            if heavy.lock_state() == 'held':
                return child
            time.sleep(0.02)
        if wait_held:
            self.fail('holder did not take the lock')
        return child

    def hold(self, seconds=5, label='other'):
        return self.spawn('run', '--label', label, '--', 'sleep', str(seconds))

    def stop(self, child):
        if child.poll() is None:
            child.kill()
        child.wait()

    def killed_at_launch(self, light=False):
        """A wrapper SIGKILLed right after the launch, before it writes the holder record; the command's group id."""
        ready = self.root / 'ready'
        command = 'import os, time; open(%r, "w").write(str(os.getpid())); time.sleep(30)' % str(ready)
        wrapper = self.spawn('run', '--', sys.executable, '-c', command, wait_held=False, light=light,
                             setup='import os, signal; h.record = lambda fd, data: os.kill(os.getpid(), signal.SIGKILL); ')
        self.assertEqual(wrapper.wait(timeout=10), -signal.SIGKILL)
        for _ in range(500):
            if ready.exists() and ready.read_text():
                break
            time.sleep(0.02)
        group = int(ready.read_text())
        self.addCleanup(self.end_group, group)
        return group

    def end_group(self, group):
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            return
        for _ in range(250):
            if not heavy.group_alive(group):
                return
            time.sleep(0.02)

    def lock_descriptors_seen_by_child(self):
        """Run a child that lists its open descriptors referring to the lock, intent or slot files, each with its
        access mode ('r' read-only, 'w' writable)."""
        report = self.root / 'report.json'
        probe = ('import fcntl, json, os, sys\n'
                 'root = sys.argv[1]\n'
                 'files = {}\n'
                 'for name in os.listdir(root):\n'
                 '    if name.endswith(".lock"):\n'
                 '        info = os.stat(os.path.join(root, name))\n'
                 '        files[(info.st_dev, info.st_ino)] = name\n'
                 'seen = []\n'
                 'for fd in range(256):\n'
                 '    try:\n'
                 '        info = os.fstat(fd)\n'
                 '    except OSError:\n'
                 '        continue\n'
                 '    if (info.st_dev, info.st_ino) in files:\n'
                 '        mode = fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE\n'
                 '        seen.append([files[(info.st_dev, info.st_ino)], "r" if mode == os.O_RDONLY else "w"])\n'
                 'json.dump({"seen": seen, "files": sorted(files.values())}, open(sys.argv[2], "w"))\n')
        code, _, err = self.run_cli('run', '--', sys.executable, '-c', probe, str(self.root), str(report))
        self.assertEqual(code, 0, err)
        return json.loads(report.read_text())


class NestedRunTest(HeavyRunBase):
    def inner(self):
        return (
            f'import sys; sys.path.insert(0, {str(ROOT)!r}); sys.path.insert(0, {str(SCRIPTS)!r})\n'
            'import contextlib, io, json, time, unittest\n'
            'from unittest import mock\n'
            'from tests.data_root_fixture import account\n'
            f'account(unittest.TestCase(), {str(self.home)!r})\n'
            'import heavy_run as h\n'
            'h.heavy_command = lambda argv: True\n'
            'h.read_load = lambda: 1.0\n'
            'err = io.StringIO()\n'
            'start = time.monotonic()\n'
            'with contextlib.redirect_stderr(err), mock.patch.object(h, "enqueue", wraps=h.enqueue) as queue, \\\n'
            '     mock.patch.object(h, "announce_waiting", wraps=h.announce_waiting) as mark:\n'
            '    code = h.main(["--poll", "0.02", "run", "--wait-seconds", "2", "--", sys.executable, "-c", "pass"])\n'
            f'with open({str(self.root / "inner.json")!r}, "w") as result:\n'
            '    json.dump([code, err.getvalue(), queue.called, mark.called, time.monotonic() - start], result)\n'
        )

    def assert_inner_refused(self):
        code, stderr, queued, marked, elapsed = json.loads((self.root / 'inner.json').read_text())
        self.assertEqual(code, 78)
        self.assertEqual(stderr, 'heavy_run: this run is inside another heavy_run; call the inner command directly\n')
        self.assertFalse(queued)
        self.assertFalse(marked)
        self.assertLess(elapsed, 5)

    def test_nested_run_refuses_before_waiting_and_the_outer_run_goes_on(self):
        heavy.metrics_module().write_consent(90)
        result = self.root / 'inner.json'
        record = heavy.record

        def delay_child_group(fd, data):
            self.wait_for(result.exists, 'the nested run did not finish before group publication', timeout=5)
            record(fd, data)

        for light in (False, True):
            with self.subTest(light=light), mock.patch.object(heavy, 'record', delay_child_group):
                self.classify = lambda argv: not light
                result.unlink(missing_ok=True)
                (self.root / heavy.INTENT_NAME).unlink(missing_ok=True)
                code, _, err = self.run_cli('run', '--wait-seconds', '3', '--max-seconds', '8', '--',
                                            sys.executable, '-c', self.inner())
                self.assertEqual(code, 0, err)
                self.assert_inner_refused()
        events = [json.loads(line) for path in (self.root / 'state').glob('events-*.jsonl')
                  for line in path.read_text().splitlines()]
        self.assertEqual([(event['outcome'], event['result'], event['last_wait'], event['wait_s']) for event in events
                          if event['event'] == 'heavy_job' and event['outcome'] == 'denied'],
                         [('denied', 'gate', 'none', 0)] * 2)

    def test_an_ancestor_in_the_recorded_second_lock_child_group_is_enough(self):
        import fcntl
        fd = heavy.open_lock(heavy.SECOND_NAME)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        record = heavy.source('fixture', ['python3'], 10, os.getpgrp(), heavy=True)
        record['pid'] = heavy.PID_LIMIT - 1
        heavy.record(fd, record)
        subprocess.run([sys.executable, '-c', self.inner()], env={'PATH': os.defpath},
                       start_new_session=True, check=True, timeout=8)
        self.assert_inner_refused()


class PassRecordTest(HeavyRunBase):
    track_passes = True

    def setUp(self):
        super().setUp()
        repo = self.home / 'checkout'
        repo.mkdir()
        here = os.getcwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, here)
        Path('.gitignore').write_text('__pycache__/\n')
        for module in ('test_first', 'test_second'):
            Path(module + '.py').write_text(
                'import unittest\nclass T(unittest.TestCase):\n    def test_pass(self):\n        pass\n')
        self.git('init', '-q')
        self.git('add', '.')
        self.git('commit', '-qm', 'Create fixture')
        self.command = [sys.executable, '-c', 'print("command ran")']

    def git(self, *args):
        subprocess.run(['git', '-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com',
                        *args], env={'PATH': os.defpath}, check=True, capture_output=True)

    def run_command(self, *options):
        return self.run_cli('run', *options, '--', *self.command)

    def test_repeat_refused(self):
        self.assertEqual(self.run_command()[0], 0)
        code, out, err = self.run_command()
        self.assertEqual((code, out), (76, ''))
        self.assertRegex(err, r"^the command already passed at this head at .*; rerun only tests that failed, "
                              r"or tests of files changed since; pass --again '<reason>' to run it anyway\.\n$")

    def test_dirty_tree_allowed(self):
        self.assertEqual(self.run_command()[0], 0)
        Path('untracked').touch()
        self.assertEqual(self.run_command()[0], 0)
        Path('untracked').unlink()
        self.assertEqual(self.run_command()[0], 76)

    def test_new_head_allowed(self):
        self.assertEqual(self.run_command()[0], 0)
        self.git('commit', '--allow-empty', '-qm', 'Advance head')
        self.assertEqual(self.run_command()[0], 0)
        self.assertEqual(self.run_command()[0], 76)

    def test_again_allowed(self):
        self.assertEqual(self.run_command()[0], 0)
        self.assertEqual(self.run_command('--again', 'synthetic explanation')[0], 0)
        self.assertEqual(self.run_command()[0], 76)
        path = self.root / 'state' / 'test-passes' / 'runs.json'
        contents = path.read_text()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertNotIn('synthetic explanation', contents)
        self.assertNotIn('command ran', contents)
        self.assertNotIn(str(self.home), contents)
        self.assertEqual(sorted(len(entry) for entry in json.loads(contents)), [1, 6])
        for reason in (' ', 'x' * 201):
            self.assertEqual(self.run_command('--again', reason)[0], 2)

    def test_off_allows_repeats_and_still_records(self):
        with mock.patch.dict(os.environ, {'PATH': os.defpath, 'FNL_NO_RERUN': 'off'}, clear=True):
            self.assertEqual(self.run_command()[0], 0)
            self.assertEqual(self.run_command()[0], 0)
        self.assertEqual(self.run_command()[0], 76)

    def test_dirty_after_does_not_record(self):
        self.command = [sys.executable, '-c', 'open("untracked", "w").close()']
        self.assertEqual(self.run_command()[0], 0)
        Path('untracked').unlink()
        self.assertEqual(self.run_command()[0], 0)
        self.assertTrue(Path('untracked').exists())

    def test_batch_skips_passed_module(self):
        prefix = ('run', '--batch', '--', sys.executable, '-m', 'unittest')
        self.assertEqual(self.run_cli(*prefix, 'test_first')[0], 0)
        code, out, _ = self.run_cli(*prefix, 'test_first', 'test_second')
        self.assertEqual(code, 0)
        self.assertIn('=== test_first SKIPPED (already passed at this head)', out)
        self.assertIn('=== test_second rc=0', out)
        self.assertIn('tests ran 1', out)

    def test_batch_preserves_grouping_and_order(self):
        prefix = ('run', '--batch')
        command = ('--', sys.executable, '-m', 'unittest', 'test_first', 'test_second')
        self.assertEqual(self.run_cli(*prefix, *command)[0], 0)
        group = ('--together', 'test_second,test_first')
        code, out, _ = self.run_cli(*prefix, *group, *command)
        self.assertEqual(code, 0)
        self.assertLess(out.index('=== test_second rc=0'), out.index('=== test_first rc=0'))
        code, out, _ = self.run_cli(*prefix, *group, *command)
        self.assertEqual(code, 0)
        self.assertIn('2 SKIPPED', out)



class HeavyRunTest(HeavyRunBase):
    def test_default_limits_follow_logical_cores(self):
        for cores, load, light_load, slots in (
                (4, 20 / 3, 4, 2), (8, 40 / 3, 8, 2), (15, 25, 15, 5), (64, 320 / 3, 64, 6),
                (None, 25, 15, 3), (0, 25, 15, 3)):
            with self.subTest(cores=cores), mock.patch.object(heavy.os, 'cpu_count', return_value=cores):
                values = heavy.limits()
                self.assertEqual((values['load'], values['light_load'], values['light_slots']),
                                 (load, light_load, slots))
        with mock.patch.object(heavy.os, 'cpu_count', side_effect=OSError):
            values = heavy.limits()
        self.assertEqual((values['load'], values['light_load'], values['light_slots']), (25, 15, 3))

    def test_each_saved_limit_overrides_only_its_default(self):
        from tests.settings_e2a_fixture import stored_settings

        for key, label, value in (('load', 'Load limit', 12), ('light_load', 'Light load', 6),
                                  ('light_slots', 'Light slots', 1)):
            expected = {'load': 40 / 3, 'light_load': 8, 'light_slots': 2, key: value}
            with self.subTest(key=key), mock.patch.object(heavy.os, 'cpu_count', return_value=8):
                (self.root / 'settings.json').unlink(missing_ok=True)
                (self.root / 'host.md').write_text(f'## Heavy jobs\n- {label}: {value}\n')
                legacy = heavy.limits()
                self.assertEqual({name: legacy[name] for name in expected}, expected)
                with stored_settings(self.root, heavy_jobs={'limits': {key: value}}):
                    converted = heavy.limits()
                    self.assertEqual({name: converted[name] for name in expected}, expected)

    def test_runs_the_command_and_returns_its_exit_status(self):
        self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'raise SystemExit(7)')[0], 7)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_a_heavy_child_inherits_only_the_read_only_lock_descriptor(self):
        # Code B2: the command holds the kernel lock through one read-only descriptor; no writable or intent one.
        result = self.lock_descriptors_seen_by_child()
        self.assertIn('heavy.lock', result['files'])
        self.assertIn('heavy-intent.lock', result['files'])
        self.assertEqual(result['seen'], [['heavy.lock', 'r']])

    def test_a_command_exiting_a_reserved_code_is_reported_as_1(self):
        for status in (75, 76, 77):
            with self.subTest(status=status):
                code, _, err = self.run_cli('run', '--', sys.executable, '-c', 'raise SystemExit(%d)' % status)
                self.assertEqual(code, 1)
                self.assertEqual(quiet(err), 'heavy_run: the command exited %d, a code heavy_run reserves; reported as 1\n'
                                 % status)

    def test_waits_then_exits_75_without_starting_or_touching_the_holder(self):
        child = self.hold()
        marker = self.root / 'ran'
        code, _, err = self.run_cli('run', '--wait-seconds', '0.2', '--', sys.executable, '-c',
                                    'open(%r, "w").close()' % str(marker))
        self.assertEqual(code, 75)
        self.assertFalse(marker.exists())
        self.assertIn('other', err)
        self.assertIsNone(child.poll())
        self.assertEqual(heavy.lock_state(), 'held')

    def test_a_held_lock_names_its_holder_before_the_deadline_then_reports_no_test_ran(self):
        """Throughput C2: the first queue report comes at once and names the synthetic holder, the cause, the elapsed
        wait and the budget left; the timeout launches nothing and leaves the holder's runtime cap unchanged."""
        child = self.spawn('run', '--label', 'synthetic-holder', '--max-seconds', '30', '--', 'sleep', '5')
        before = self.holder_record()
        marker = self.root / 'ran'
        # Without the memory gates the lock is the first cause; with them the memory window's first poll reports first.
        with mock.patch.object(heavy, 'memory_gates_available', return_value=False), \
                mock.patch.object(heavy, 'process_age', return_value=0):
            code, _, err = self.run_cli('run', '--wait-seconds', '0.3', '--', sys.executable, '-c',
                                        'open(%r, "w").close()' % str(marker))
        self.assertEqual(code, 75)
        self.assertFalse(marker.exists())
        lines = err.splitlines()
        self.assertRegex(lines[0], r'^heavy_run: waiting on lock; holder synthetic-holder; waited \d+ s; \d+ s of the '
                                   r'wait budget left; second heavy job (needs both repository codes|must be from a different repository)$')
        self.assertEqual(sum(line.startswith('heavy_run: waiting') for line in lines), 1)  # rate-limited
        self.assertTrue(lines[-1].startswith('no test ran: '), err)
        self.assertEqual(json.loads(self.lock_path().read_text())['deadline'], before['deadline'])
        self.assertIsNone(child.poll())

    def test_a_dispatch_holder_is_named_by_its_dispatch_id(self):
        self.spawn('run', '--label', 'synthetic-holder', '--', 'sleep', '5', extra_env={'FNL_DISPATCH_ID': 'd-0001'})
        self.holder_record()
        with mock.patch.object(heavy, 'memory_gates_available', return_value=False), \
                mock.patch.object(heavy, 'process_age', return_value=0):
            _, _, err = self.run_cli('run', '--wait-seconds', '0.1', '--', sys.executable, '-c', 'pass')
        self.assertIn('holder dispatch d-0001;', err.splitlines()[0])

    def test_an_unreadable_holder_is_reported_as_unknown(self):
        import fcntl
        held = os.open(self.lock_path(), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, held)
        fcntl.flock(held, fcntl.LOCK_EX)
        self.lock_path().write_text('not a record\n')
        _, _, err = self.run_cli('run', '--wait-seconds', '0.1', '--', sys.executable, '-c', 'pass')
        self.assertIn('holder unknown;', err.splitlines()[0])

    def test_each_wait_cause_is_named(self):
        for attribute, value, kind in (('load', 30.0, 'load'), ('free', 0.5, 'memory')):
            setattr(self, attribute, value)
            _, _, err = self.run_cli('run', '--wait-seconds', '0.1', '--', sys.executable, '-c', 'pass')
            self.assertTrue(err.startswith('heavy_run: waiting on %s; holder unknown;' % kind), err)
            self.load, self.free = 1.0, 8.0

    def test_load_and_memory_gate_the_start(self):
        for attribute, value in (('load', 30.0), ('load', None), ('free', 0.5)):
            setattr(self, attribute, value)
            code, _, err = self.run_cli('run', '--wait-seconds', '0.1', '--', sys.executable, '-c', 'pass')
            self.assertEqual(code, 75, attribute)
            gate = 'load' if attribute == 'load' else 'memory minimum'
            self.assertIn(f'no test ran: {gate}', err)
            self.load, self.free = 1.0, 8.0
        self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)

    def test_plain_unit_tests_can_start_at_load_limit_with_readable_fallback(self):
        # Plain unit tests the heavy list does not name are light (669ab335): their limit is the light load.
        self.classify = lambda argv: False
        self.load, self.free, self.pressure = heavy.DEFAULTS['light_load'], 2.0, None
        clock = [0]

        def sleep(seconds):
            clock[0] += seconds

        with mock.patch.object(heavy, 'read_load', lambda: self.load + (clock[0] < 3)), \
                mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), \
                mock.patch.object(heavy.time, 'sleep', sleep), \
                mock.patch.object(heavy.subprocess, 'Popen', side_effect=OSError) as start:
            code, _, _ = self.run_cli('run', '--wait-seconds', '10', '--',
                                      'python3', '-m', 'unittest', 'tests.test_one', 'tests.test_two', poll='1')
        self.assertEqual(code, 127)  # admission reached the deliberately failing launch
        self.assertEqual(start.call_count, 1)
        self.assertEqual(clock[0], 3)

    def test_unit_test_fallback_requires_free_memory_and_swapouts_and_respects_critical_pressure(self):
        self.classify = lambda argv: False  # the unit test tier applies only to light plain unit tests (669ab335)
        for free, pressure, swapped, reason in (
                (None, None, 0, 'free memory is unreadable'),
                (0.1, None, 0, 'memory minimum'),
                (2.0, None, None, 'the swap-out count is unreadable'),
                (2.0, 'critical', 0, 'memory pressure is critical')):
            with self.subTest(reason=reason):
                self.free, self.pressure, self.swapped = free, pressure, swapped
                code, _, err = self.run_cli('run', '--wait-seconds', '0.06', '--',
                                            'python3', '-m', 'unittest', 'tests.test_one')
                self.assertEqual(code, 75)
                self.assertIn(reason, err)

    def test_mixed_case_discovery_waits_at_the_heavy_floor_without_launching(self):
        self.free = 1.0
        with mock.patch.object(heavy.subprocess, 'Popen', side_effect=OSError) as launch:
            code, _, err = self.run_cli('run', '--wait-seconds', '0.06', '--',
                                        'python3', '-m', 'unittest', 'DiScOvEr')
        self.assertEqual(launch.call_count, 0, 'discovery reached the launch boundary')
        self.assertEqual(code, 75)
        self.assertIn('memory minimum 4.0 GB', err)

    def test_unit_ceiling_samples_group_rss_and_stops_surviving_workers(self):
        self.classify = lambda argv: False  # the ceiling applies only to light plain unit tests (669ab335)
        command = ['python3', '-m', 'unittest', 'tests.some_module']
        config = self.root / 'host.md'
        config.write_text('## Heavy jobs\n- Unit test memory ceiling GB: 1\n')
        config.chmod(0o600)
        for argv, second, expected, message in (
                (command, 2 ** 30 + 1, 125, 'heavy_run: Unit test memory ceiling GB exceeded'),
                (command, None, 125, 'heavy_run: could not check Unit test memory ceiling GB'),
                (['python3', 'build.py'], None, 0, '')):
            with self.subTest(argv=argv, reading=second):
                clock, signals, samples = [0], [], []
                # The leader exits at t=1. A worker stays until SIGKILL, or until t=30 for a normal exit.
                child = mock.Mock(pid=42)
                child.poll.side_effect = lambda: 0 if clock[0] else None

                def sleep(seconds):
                    clock[0] += 1

                def sample(group):
                    self.assertEqual(group, child.pid)
                    samples.append(clock[0])
                    return 2 ** 30 if len(samples) == 1 else second

                def alive(group):
                    return clock[0] < 30 and not any(sig == signal.SIGKILL for _, _, sig in signals)

                with mock.patch.object(heavy, 'resource_wait_kind', return_value=(None, None)), \
                        mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), \
                        mock.patch.object(heavy.time, 'sleep', sleep), mock.patch.object(heavy, 'group_alive', alive), \
                        mock.patch.object(heavy.subprocess, 'Popen', return_value=child), \
                        mock.patch.object(heavy, 'group_rss_bytes', sample), mock.patch.object(heavy.signal, 'signal'), \
                        mock.patch.object(heavy.os, 'killpg', lambda g, sig: signals.append((clock[0], g, sig))):
                    code, _, err = self.run_cli('run', '--', *argv)
                self.assertEqual((code, err), (expected, message + '\n' if message else ''))
                self.assertEqual(samples, [0, 15] if expected else [])
                self.assertEqual(signals, [(15, 42, signal.SIGTERM), (25, 42, signal.SIGKILL)] if expected else [])
                self.assertEqual(self.lock_path().read_bytes(), b'')

    def test_finished_unit_group_keeps_its_status_when_it_disappears_during_a_sample(self):
        self.classify = lambda argv: False  # a plain unit test the heavy list does not name (669ab335)
        child = mock.Mock(pid=42)
        child.poll.side_effect = [None, 7]
        with mock.patch.object(heavy, 'group_rss_bytes', return_value=None) as sample, \
                mock.patch.object(heavy.subprocess, 'Popen', return_value=child), \
                mock.patch.object(heavy, 'group_alive', return_value=False), mock.patch.object(heavy.signal, 'signal'), \
                mock.patch.object(heavy.os, 'killpg') as send:
            code, _, err = self.run_cli('run', '--', 'python3', '-m', 'unittest', 'tests.some_module')
        self.assertEqual((code, quiet(err)), (7, ''))
        sample.assert_called_once_with(child.pid)
        send.assert_not_called()

    def test_other_commands_do_not_use_the_unit_test_memory_tier(self):
        self.pressure = None
        for command in (('docker', 'compose', 'up'), ('python3', '-m', 'unittest'),
                        ('python3', '-m', 'unittest', 'discover'),
                        ('python3', '-m', 'unittest', '-k', 'pattern'),
                        ('python3', '-m', 'unittest', 'tests.a', 'tests.b', 'tests.c')):
            with self.subTest(command=command):
                self.free = 1.0
                code, _, err = self.run_cli('run', '--wait-seconds', '0.06', '--', *command, poll='0.06')
                self.assertEqual(code, 75)
                self.assertIn('memory minimum 4.0 GB', err)
                self.free = 8.0
                code, _, err = self.run_cli('run', '--wait-seconds', '0.06', '--', *command, poll='0.06')
                self.assertEqual(code, 75)
                self.assertIn('memory pressure is unreadable', err)

    def test_a_unit_test_command_the_heavy_list_names_keeps_the_heavy_memory_tier(self):
        config = self.root / 'host.md'
        config.write_text('## Heavy jobs\n- Heavy command: python3 -m unittest tests.heavy_module\n')
        config.chmod(0o600)
        self.pressure = None
        self.free = 1.0
        code, _, err = self.run_cli('run', '--wait-seconds', '0.06', '--',
                                    'python3', '-m', 'unittest', 'tests.heavy_module', poll='0.06')
        self.assertEqual(code, 75)
        self.assertIn('memory minimum 4.0 GB', err)

    def test_memory_pressure_warning_only_blocks_below_the_memory_minimum(self):
        for level, free, status, reason in (
                ('warning', 3.9, 75, 'memory pressure is warning'),
                ('warning', 4.0, 0, ''),
                ('warning', 7.2, 0, ''),
                ('critical', 7.2, 75, 'memory pressure is critical')):
            with self.subTest(level=level, free=free):
                self.pressure, self.free = level, free
                if status == 0:
                    code, _, err = self.run_cli('run', '--wait-seconds', '15', '--', sys.executable, '-c', 'pass')
                else:
                    # Advance to the wait cap only after admission actually reports the memory block.
                    clock = [0.0]

                    def finish_wait(_):
                        clock[0] = 15.0

                    with mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), \
                            mock.patch.object(heavy.time, 'sleep', finish_wait):
                        code, _, err = self.run_cli('run', '--wait-seconds', '15', '--', sys.executable, '-c', 'pass')
                self.assertEqual(code, status)
                self.assertTrue(('no test ran: ' + reason) in err if reason else quiet(err) == '', err)

    def test_pressure_read_failures_stop_admission_and_release_the_heavy_wait(self):
        heavy.metrics_module().write_consent(90)
        for load, readings, polls, wait_kind in (
                (1.0, [None], 3, 'memory'),
                (31.0, [None], 3, 'load'),
                (31.0, [None, None, 'normal'], 6, 'load')):
            with self.subTest(load=load, readings=readings):
                self.classify = lambda argv: True
                self.load = load
                clock = [0]

                def sleep(seconds):
                    clock[0] += seconds

                with mock.patch.object(heavy, 'read_pressure', side_effect=readings + [None] * 10) as pressure, \
                        mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), \
                        mock.patch.object(heavy.time, 'sleep', sleep), \
                        mock.patch.object(heavy, 'record_job') as record, \
                        mock.patch.object(heavy.subprocess, 'Popen', side_effect=OSError) as launch:
                    code, _, err = self.run_cli('run', '--wait-seconds', '10', '--', 'build', poll='1')
                self.assertEqual(code, 75)
                launch.assert_not_called()
                self.assertEqual(pressure.call_count, polls)
                self.assertEqual(clock[0], polls - 1)
                self.assertTrue(err.startswith('heavy_run: waiting on %s;' % wait_kind), err)
                self.assertEqual(quiet(err), 'no test ran: memory pressure cannot be read here. '
                                 'Run the command outside the sandbox.\n')
                outcome = 'gave-up-memory' if wait_kind == 'memory' else 'gave-up-timeout'
                record.assert_called_once_with(outcome, 'none', wait_kind, polls - 1, None, 0)
                self.assertEqual(list((self.root / heavy.TICKETS).iterdir()), [])
                self.classify = lambda argv: False
                self.load = 1.0
                with mock.patch.object(heavy.subprocess, 'Popen', side_effect=OSError) as launch:
                    code, _, _ = self.run_cli('run', '--wait-seconds', '0.1', '--',
                                              'python3', '-m', 'unittest', 'tests.test_one')
                self.assertEqual(code, 127)
                launch.assert_called_once()

    def test_unreadable_pressure_explains_how_to_split_a_heavy_unittest_group(self):
        self.classify = lambda argv: True
        with mock.patch.object(heavy, 'read_pressure', return_value=None), \
                mock.patch.object(heavy.time, 'sleep'), \
                mock.patch.object(heavy.subprocess, 'Popen', side_effect=OSError) as launch:
            code, _, err = self.run_cli('run', '--wait-seconds', '10', '--', 'python3', '-m', 'unittest',
                                        'tests.test_one', 'tests.test_two', 'tests.test_three', poll='1')
        self.assertEqual(code, 75)
        launch.assert_not_called()
        self.assertEqual(quiet(err), 'no test ran: memory pressure cannot be read here. '
                         'Run at most two unittest modules per command.\n')

    def test_an_unreadable_swap_out_count_never_passes(self):
        self.swapped = None
        code, _, err = self.run_cli('run', '--wait-seconds', '0.1', '--', sys.executable, '-c', 'pass')
        self.assertEqual(code, 75)
        self.assertIn('swap-out', err)

    def test_status_shows_the_pressure_state(self):
        self.pressure = 'warning'
        self.assertIn('pressure: warning', self.run_cli('status')[1])
        self.pressure = None
        self.assertIn('pressure: unknown', self.run_cli('status')[1])

    def test_unreadable_free_memory_waits_on_macos_but_not_on_platforms_without_readings(self):
        self.free = None
        code, _, err = self.run_cli('run', '--wait-seconds', '0.06', '--', sys.executable, '-c', 'pass')
        self.assertEqual(code, 75)
        self.assertIn('free memory is unreadable', err)
        self.assertIn('memory: unknown', self.run_cli('status')[1])
        with mock.patch.object(heavy, 'memory_gates_available', lambda: False):
            self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)

    def test_two_processes_racing_for_a_free_lock_start_exactly_one(self):
        gate, release = (self.root / name for name in ('start-race', 'release-winner'))
        contenders = [self.root / ('contender-%s' % number) for number in range(2)]
        runners = [self.root / ('running-%s' % number) for number in range(2)]
        wait_for_file = (
            'def await_file(path):\n'
            '    deadline = time.monotonic() + 45\n'
            '    while not path.exists():\n'
            '        if time.monotonic() >= deadline:\n'
            '            raise SystemExit("fixture did not release the gate")\n'
            '        time.sleep(0.01)\n'
        )
        imports = 'import time\nfrom pathlib import Path\n'
        children = []
        try:
            for contender, running in zip(contenders, runners):
                setup = imports + wait_for_file + f'Path({str(contender)!r}).touch()\nawait_file(Path({str(gate)!r}))\n'
                command = imports + wait_for_file + f'Path({str(running)!r}).touch()\nawait_file(Path({str(release)!r}))\n'
                children.append(self.spawn('run', '--wait-seconds', '3', '--max-seconds', '60', '--',
                                           sys.executable, '-c', command, wait_held=False, setup='\n' + setup))
            self.wait_for(lambda: all(ready.exists() for ready in contenders), 'contenders did not reach the gate',
                          timeout=20)
            self.assertEqual(heavy.lock_state(), 'free')
            gate.touch()
            self.wait_for(lambda: any(child.poll() is not None for child in children), 'no contender timed out',
                          timeout=20)
            self.assertEqual(sum(running.exists() for running in runners), 1)
            self.assertEqual(heavy.lock_state(), 'held')
        finally:
            release.touch()
            gate.touch()
        self.assertEqual(sorted(child.wait(timeout=20) for child in children), [0, 75])

    def test_wrapper_signal_reaches_the_child_and_the_lock_waits_for_it(self):
        armed, ready, received, release = (self.root / name for name in ('armed', 'ready', 'received', 'release'))
        code = f"""from pathlib import Path
import signal
import sys
import time

def on_term(*_):
    Path({str(received)!r}).touch()
    deadline = time.monotonic() + 45
    while not Path({str(release)!r}).exists():
        if time.monotonic() >= deadline:
            sys.exit(1)
        time.sleep(0.01)
    sys.exit(5)

signal.signal(signal.SIGTERM, on_term)
Path({str(ready)!r}).touch()
deadline = time.monotonic() + 45
while not Path({str(release)!r}).exists() and time.monotonic() < deadline:
    time.sleep(0.01)
sys.exit(1)
"""
        setup = (
            '\nfrom pathlib import Path\n'
            'supervise = h.supervise\n'
            'def armed_supervise(*args, **kwargs):\n'
            f'    Path({str(armed)!r}).touch()\n'
            '    return supervise(*args, **kwargs)\n'
            'h.supervise = armed_supervise\n'
        )
        holder = self.spawn('run', '--max-seconds', '60', '--', sys.executable, '-c', code,
                            wait_held=False, setup=setup)
        try:
            self.wait_for(lambda: armed.exists() and ready.exists(), 'signal handlers were not ready', timeout=20)
            holder.send_signal(signal.SIGTERM)
            self.wait_for(received.exists, 'child did not receive SIGTERM', timeout=20)
            self.assertEqual(heavy.lock_state(), 'held')
        finally:
            release.touch()
        self.assertEqual(holder.wait(timeout=20), 5)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_startup_signals_reach_the_child_before_supervision(self):
        child = types.SimpleNamespace(pid=12345)
        for number in (signal.SIGINT, signal.SIGTERM):
            for during_launch in (True, False):
                with self.subTest(number=number, during_launch=during_launch), contextlib.ExitStack() as cleanup:
                    for watched in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                        cleanup.callback(signal.signal, watched, signal.signal(watched, signal.SIG_IGN))

                    def launch(*args, **kwargs):
                        if during_launch:
                            signal.raise_signal(number)
                        return child

                    def record(*args):
                        if not during_launch:
                            signal.raise_signal(number)

                    def supervise(*args):
                        forward.assert_called_once_with(child.pid, number)
                        return -number, None, None

                    with mock.patch.object(heavy.subprocess, 'Popen', side_effect=launch), \
                            mock.patch.object(heavy, 'record', side_effect=record), \
                            mock.patch.object(heavy, 'signal_group') as forward, \
                            mock.patch.object(heavy, 'group_alive', return_value=False), \
                            mock.patch.object(heavy, 'supervise', side_effect=supervise):
                        code, _, _ = self.run_cli('run', '--', sys.executable, '-c', 'pass')
                    self.assertEqual(code, 128 + number)
                    self.assertEqual(signal.getsignal(number), signal.SIG_IGN)

    def test_a_wrapper_killed_before_its_record_leaves_the_command_holding_the_lock(self):
        # Code B2: from the launch on, the command's group holds the kernel lock, so the record is no longer the only
        # protection; the next heavy start and the next light start both wait until that group ends.
        group = self.killed_at_launch()
        self.assertEqual(heavy.lock_state(), 'held')
        self.assertIsNotNone(heavy.starting_pid(self.lock_path().read_bytes()))
        marker = self.root / 'second'
        for classify in (True, False):
            with self.subTest(heavy=classify):
                self.classify = lambda argv, value=classify: value
                code, _, err = self.run_cli('run', '--wait-seconds', '0.2', '--', sys.executable, '-c',
                                            'open(%r, "w").close()' % str(marker))
                self.assertEqual(code, 75)
                self.assertIn('another heavy job holds the lock', err)
        self.assertFalse(marker.exists())
        self.end_group(group)
        # Light first: a heavy run made in this process leaves its pending mark under this live pid until its wait cap
        # (a mark lasts until its wrapper exits), so a light run after it in the same process would wait out that cap.
        # A bounded wait turns any regression into a failure instead of a hang.
        for classify in (False, True):
            self.classify = lambda argv, value=classify: value
            code, _, err = self.run_cli('run', '--wait-seconds', '5', '--', sys.executable, '-c', 'pass')
            self.assertEqual(code, 0, err)

    def test_killed_wrapper_with_a_default_popen_grandchild_still_blocks_a_second_job(self):
        launcher = 'import subprocess, sys; subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])'
        wrapper = self.spawn('run', '--', sys.executable, '-c', launcher)
        time.sleep(0.4)
        wrapper.kill()
        wrapper.wait()
        marker = self.root / 'second'
        code, _, err = self.run_cli('run', '--wait-seconds', '0.2', '--', sys.executable, '-c',
                                    'open(%r, "w").close()' % str(marker))
        self.assertEqual(code, 75)
        self.assertIn('stopped wrapper', err)
        self.assertFalse(marker.exists())
        self.assertIn('still running', self.run_cli('status')[1])
        for _ in range(100):
            if 'still running' not in self.run_cli('status')[1]:
                break
            time.sleep(0.05)
        self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)

    def test_a_live_wrapper_waits_for_what_the_command_left_running(self):
        launcher = 'import subprocess, sys; subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.8)"])'
        wrapper = self.spawn('run', '--', sys.executable, '-c', launcher)
        time.sleep(0.4)
        self.assertIsNone(wrapper.poll())
        self.assertEqual(heavy.lock_state(), 'held')
        self.assertEqual(wrapper.wait(timeout=5), 0)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_record_carries_the_source_without_paths_or_arguments(self):
        repo = self.home / 'projects' / 'demo-repo'
        (repo / '.git').mkdir(parents=True)
        child = self.spawn('run', '--label', 'tests', '--', 'sleep', '3', cwd=repo, extra_env={'FNL_DISPATCH_ID': 'd20261109-000000-abcd'})
        age = mock.patch.object(heavy, 'process_age', side_effect=lambda pid: 0 if pid == child.pid else None)
        age.start()
        self.addCleanup(age.stop)
        for _ in range(100):
            data = heavy.holder()
            if data:
                break
            time.sleep(0.02)
        self.assertEqual((data['label'], data['repo_name'], data['dispatch'], data['exe']),
                         ('tests', 'demo-repo', 'd20261109-000000-abcd', 'sleep'))
        self.assertRegex(data['repo'], r'^[0-9a-f]{8}$')
        self.assertEqual((data['pid'], data['child'] > 0), (child.pid, True))
        self.assertEqual(data['deadline'] - data['started'], 5400)
        for value in data.values():
            self.assertNotIn('/', str(value))
        self.assertNotIn('3', str(data['exe']))
        text = self.run_cli('status')[1]
        for expected in ('tests', 'demo-repo', 'd20261109-000000-abcd', 'command: sleep', 'at most 5400 s'):
            self.assertIn(expected, text)
        self.assertNotIn(str(self.home), text)

    def test_maximum_run_time_stops_the_command_and_frees_the_lock(self):
        code, _, err = self.run_cli('run', '--max-seconds', '0.3', '--', 'sleep', '30')
        self.assertEqual(code, 124)
        self.assertIn('maximum run time', err)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_maximum_run_time_also_covers_a_worker_left_after_the_command_exits(self):
        launcher = 'import subprocess, sys; subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])'
        started = time.monotonic()
        code, _, err = self.run_cli('run', '--max-seconds', '0.4', '--', sys.executable, '-c', launcher)
        self.assertEqual(code, 124)
        self.assertIn('maximum run time', err)
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_an_old_record_does_not_free_a_group_that_is_still_running(self):
        worker = subprocess.Popen(['sleep', '30'], start_new_session=True)
        self.addCleanup(self.stop, worker)
        long_ago = int(time.time()) - 100000
        self.lock_path().write_text('{"v":1,"pid":1,"child":%d,"started":%d,"deadline":%d,"label":"old"}\n'
                                    % (worker.pid, long_ago, long_ago + 60))
        os.chmod(self.lock_path(), 0o600)
        marker = self.root / 'second'
        code, _, err = self.run_cli('run', '--wait-seconds', '0.2', '--', sys.executable, '-c',
                                    'open(%r, "w").close()' % str(marker))
        self.assertEqual(code, 75)
        self.assertIn('stopped wrapper', err)
        self.assertFalse(marker.exists())
        worker.kill()
        worker.wait()
        self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)

    def test_runtime_numbers_must_be_positive_and_finite_before_anything_starts(self):
        marker = self.root / 'ran'
        for option, value in (('--max-minutes', 'nan'), ('--max-minutes', 'inf'), ('--max-minutes', '0'),
                              ('--max-seconds', '-1'), ('--wait-seconds', 'nan')):
            code, _, err = self.run_cli('run', option, value, '--', sys.executable, '-c',
                                        'open(%r, "w").close()' % str(marker))
            self.assertEqual(code, 2, (option, value))
            self.assertFalse(marker.exists())
        self.assertEqual(heavy.lock_state(), 'free')

    def test_the_wait_cap_is_checked_before_a_late_attempt(self):
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        attempts = []

        def gate(config, watch=None):
            attempts.append(clock[0])
            return ('busy', 'load') if clock[0] < 5 else (None, None)

        with mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), mock.patch.object(heavy.time, 'sleep', sleep), \
                mock.patch.object(heavy, 'resource_wait_kind', gate):
            code, _, err = self.run_cli('run', '--wait-seconds', '3', '--', sys.executable, '-c', 'pass', poll='2')
        self.assertEqual(code, 75)
        self.assertTrue(all(moment <= 3 for moment in attempts), attempts)
        self.assertIn('busy', err)

    def test_a_single_spurious_missing_file_while_creating_the_lock_is_retried(self):
        real = os.open
        calls = []

        def flaky(path, *args, **kwargs):
            if path == heavy.LOCK_NAME and not calls:
                calls.append(path)
                raise FileNotFoundError()
            return real(path, *args, **kwargs)

        with mock.patch.object(heavy.os, 'open', flaky):
            self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)
        self.assertEqual(calls, [heavy.LOCK_NAME])

    def test_a_slow_resource_reading_that_crosses_the_wait_cap_starts_nothing(self):
        clock = [0.0]

        def gate(config, watch=None):
            clock[0] += 2.0
            return None, None

        marker = self.root / 'ran'
        with mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), mock.patch.object(heavy.time, 'sleep', lambda s: None), \
                mock.patch.object(heavy, 'resource_wait_kind', gate):
            code, _, err = self.run_cli('run', '--wait-seconds', '1', '--', sys.executable, '-c',
                                        'open(%r, "w").close()' % str(marker))
        self.assertEqual(code, 75)
        self.assertFalse(marker.exists())
        self.assertEqual(heavy.lock_state(), 'free')
        self.assertIn('no test ran: the wait cap', err)

    def test_patching_resource_wait_alone_leaves_run_unaffected(self):
        with mock.patch.object(heavy, 'resource_wait', lambda config, watch=None: 'busy'):
            self.assertEqual(self.run_cli('run', '--wait-seconds', '0.2', '--', sys.executable, '-c', 'pass')[0], 0)
        self.load = 30.0
        self.assertEqual(heavy.resource_wait(heavy.limits())[:4], 'load')
        self.assertEqual(heavy.resource_wait_kind(heavy.limits())[1], 'load')

    def test_out_of_range_process_ids_in_a_record_read_as_unknown_and_never_reach_a_signal(self):
        now = int(time.time())
        held = os.open(self.lock_path(), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            for field, value in (('pid', 2 ** 31), ('child', 2 ** 31), ('child', 2 ** 40 - 1), ('pid', 0), ('child', 0)):
                record = {'v': 1, 'pid': os.getpid(), 'child': None, 'started': now, 'deadline': now + 60, 'label': 'x'}
                record[field] = value
                self.lock_path().write_text(__import__('json').dumps(record) + '\n')
                real = heavy.os.killpg

                def guarded(group, number, real=real):
                    if not 0 < group < 2 ** 31:
                        raise AssertionError('signal sent to %r' % group)
                    return real(group, number)

                with mock.patch.object(heavy.os, 'killpg', guarded):
                    code, out, _ = self.run_cli('status')
                    self.assertEqual(code, 0, (field, value))
                    self.assertIn('free', out)
                    self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0, (field, value))
                self.lock_path().write_text('')
        finally:
            os.close(held)

    def test_a_group_that_survives_the_kill_grace_keeps_its_record_and_blocks_the_next_start(self):
        worker = subprocess.Popen(['sleep', '30'], start_new_session=True)
        self.addCleanup(self.stop, worker)
        clock = [0.0]
        real_kill = heavy.os.killpg

        def ignore_kills(group, number):
            if number == 0:
                return real_kill(group, 0)
            return None

        def sleep(seconds):
            clock[0] += 5

        with mock.patch.object(heavy, 'subprocess', mock.MagicMock(Popen=lambda *a, **k: worker, SubprocessError=Exception, run=subprocess.run, TimeoutExpired=subprocess.TimeoutExpired)), \
                mock.patch.object(heavy.os, 'killpg', ignore_kills), mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), \
                mock.patch.object(heavy.time, 'sleep', sleep):
            code, _, err = self.run_cli('run', '--max-seconds', '1', '--', 'sleep', '30')
        self.assertEqual(code, 124)
        self.assertIn(str(worker.pid).encode(), self.lock_path().read_bytes())
        marker = self.root / 'second'
        code, _, err = self.run_cli('run', '--wait-seconds', '0.2', '--', sys.executable, '-c',
                                    'open(%r, "w").close()' % str(marker))
        self.assertEqual(code, 75)
        self.assertFalse(marker.exists())

    def test_the_script_runs_as_its_own_isolated_entry_point(self):
        done = subprocess.run([sys.executable, '-I', str(SCRIPTS / 'heavy_run.py'), '--help'],
                              capture_output=True, text=True, timeout=30, env={'PATH': os.environ['PATH']})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('status', done.stdout)

    def test_a_finished_job_leaves_no_record_to_misread_as_the_next_holder(self):
        self.assertEqual(self.run_cli('run', '--label', 'alpha', '--', sys.executable, '-c', 'pass')[0], 0)
        self.assertEqual(self.lock_path().read_bytes(), b'')

    def test_malformed_owner_records_read_as_unknown(self):
        now = int(time.time())
        held = os.open(self.lock_path(), os.O_RDWR | os.O_CREAT, 0o600)
        import fcntl
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            for label in ('null', '1', '[]', '"bad/label"'):
                self.lock_path().write_text('{"v":1,"pid":%d,"child":null,"started":%d,"deadline":%d,"label":%s}\n'
                                            % (os.getpid(), now, now + 60, label))
                code, out, _ = self.run_cli('status')
                self.assertEqual(code, 0, label)
                self.assertIn('held, owner unknown', out, label)
            self.lock_path().write_text('{"v":1,"pid":%d,"child":null,"started":%d,"deadline":%d,"label":"ok","exe":7}\n'
                                        % (os.getpid(), now, now + 60))
            self.assertIn('held, owner unknown', self.run_cli('status')[1])
        finally:
            os.close(held)

    def test_lock_does_not_move_with_the_data_root(self):
        first = heavy.lock_identity()
        moved = self.home / 'elsewhere'
        moved.mkdir()
        (self.root / 'root.json').write_text('{"root": "%s", "id": "x"}' % moved)
        self.assertEqual(heavy.lock_identity(), first)
        self.assertEqual(self.lock_path().parent, self.root)

    def test_status_shows_holder_only_when_tied_to_a_live_process(self):
        self.assertIn('free', self.run_cli('status')[1])
        child = self.hold(label='alpha')
        age = mock.patch.object(heavy, 'process_age',
                                side_effect=lambda pid: 0 if pid == child.pid and child.poll() is None else None)
        age.start()
        self.addCleanup(age.stop)
        for _ in range(100):
            text = self.run_cli('status')[1]
            if 'alpha' in text:
                break
            time.sleep(0.03)
        self.assertIn('held', text)
        self.assertIn('alpha', text)
        self.assertNotIn(str(self.home), text)
        child.kill()
        child.wait()
        self.lock_path().write_text('{"v":1,"pid":%d,"child":1,"started":%d,"deadline":%d,"label":"alpha"}\n' % (child.pid, int(time.time()), int(time.time()) + 60))
        os.chmod(self.lock_path(), 0o600)
        # A complete record whose process is gone must read as unknown, never as the holder.
        held = os.open(self.lock_path(), os.O_RDWR)
        import fcntl
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            text = self.run_cli('status')[1]
        finally:
            os.close(held)
        self.assertIn('held, owner unknown', text)
        self.assertNotIn('alpha', text)

    def test_refuses_a_symlinked_or_foreign_lock_location(self):
        target = self.root / 'elsewhere'
        target.write_text('')
        self.lock_path().symlink_to(target)
        self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 78)
        self.lock_path().unlink()
        self.lock_path().write_text('')
        os.chmod(self.lock_path(), 0o666)
        self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 78)

    def test_detached_launches_are_refused_before_the_lock_is_taken(self):
        for command in (['docker', 'compose', 'up', '-d'], ['docker-compose', 'up', '-d'],
                        ['docker', 'compose', 'run', '-d', 'web'], ['docker', 'run', '--detach', 'image'],
                        ['docker', 'container', 'run', '-dit', 'image']):
            code, _, err = self.run_cli('run', '--', *command)
            self.assertEqual(code, 64, command)
            self.assertIn('foreground', err)
            self.assertEqual(heavy.lock_state(), 'free')

    def test_artificial_load_is_refused_before_launch(self):
        commands = [
            ('node', '-e', 'while(true) {}'),
            ('node', '--eval=while (true) {}'),
            ('node', '-e', 'for(;;) {}'),
            ('python3', '-c', 'while(True): pass'),
            ('bash', '-c', 'while :; do :; done'),
            ('sh', '-c', 'for i in $(seq 11); do python3 -m unittest tests.test_x; done'),
            ('zsh', '-c', 'seq 11 | xargs -I{} pytest tests/test_x.py'),
            *((name,) for name in ('stress', 'stress-ng', '/usr/bin/yes', 'cpuburn')),
        ]
        # If the refusal regresses, fail at the lock without launching any fixture.
        with mock.patch.object(heavy, 'open_lock', side_effect=heavy.Refused('synthetic lock')):
            for command in commands:
                with self.subTest(command=command):
                    code, _, err = self.run_cli('run', '--', *command)
                    self.assertEqual((code, err), (2, 'artificial load is not allowed (checks "Proportion")\n'))

    def test_targeted_unittest_can_start(self):
        folder = self.home / 'tests'
        folder.mkdir()
        (folder / '__init__.py').touch()
        (folder / 'test_x.py').write_text(
            'import unittest\nclass Target(unittest.TestCase):\n    def test_runs(self):\n        pass\n')
        cwd = os.getcwd()
        os.chdir(self.home)
        # heavy_run passes the child's stderr to file descriptor 2 itself, past redirect_stderr: capture that
        # descriptor too, so the inner unittest summary never reaches this run's own stderr and a batch reading it
        # sees one summary only.
        saved = os.dup(2)
        with tempfile.TemporaryFile() as inner:
            try:
                os.dup2(inner.fileno(), 2)
                code = self.run_cli('run', '--', 'python3', '-m', 'unittest', 'tests.test_x')[0]
            finally:
                os.dup2(saved, 2)
                os.close(saved)
                os.chdir(cwd)
            inner.seek(0)
            self.assertEqual(code, 0)
            self.assertIn(b'Ran 1 test', inner.read())

    WORKER = 'd20261209-101500-a1b2'

    def worker_repo(self, body='pass', module=None):
        """A committed synthetic repository with one test module (`module` replaces its whole text)."""
        repo = self.home / 'repo'
        (repo / 'tests').mkdir(parents=True)
        (repo / 'tests' / '__init__.py').touch()
        (repo / '.gitignore').write_text('__pycache__/\n')  # as in a real repository
        (repo / 'tests' / 'test_x.py').write_text(module or (
            'import unittest\nclass Target(unittest.TestCase):\n    def test_runs(self):\n        %s\n'
            '    @unittest.skip("synthetic")\n    def test_skipped(self):\n        pass\n' % body))
        git = ['git', '-c', 'user.name=synthetic', '-c', 'user.email=synthetic@example.com', '-C', str(repo)]
        env = {'PATH': os.environ['PATH'], 'HOME': str(self.home), 'GIT_CONFIG_NOSYSTEM': '1'}
        for command in (['init', '-q'], ['add', '.'], ['commit', '-q', '-m', 'synthetic']):
            subprocess.run([*git, *command], env=env, check=True, capture_output=True)
        head = subprocess.run([*git, 'rev-parse', 'HEAD'], env=env, check=True, capture_output=True, text=True).stdout.strip()
        return repo, head

    def run_worker(self, repo, signal_names=True, *command, patch='', options=(), cwd=None):
        """The wrapper as its own process, in a synthetic environment, with its output captured."""
        pre = ('import sys, pwd, types; sys.path.insert(0, %r); '
               'pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_dir=%r); import heavy_run as h; '
               'h.read_load = lambda: 1.0; h.read_free_gb = lambda: 8.0; h.read_pressure = lambda: "normal"; '
               'h.read_swapout_bytes = lambda: 0; h.DEFAULTS["memory_window_seconds"] = 0.01; '
               % (str(SCRIPTS), str(self.home))) + patch
        argv = ['--poll', '0.02', 'run', *options, '--', *(command or ('python3', '-m', 'unittest', 'tests.test_x'))]
        env = {'PATH': os.environ['PATH']}
        if signal_names:
            env.update(FNL_DISPATCH_ID=self.WORKER, FNL_RUN_ROLE='worker')
        return subprocess.run([sys.executable, '-c', pre + 'sys.exit(h.main(%r))' % (argv,)], cwd=cwd or repo, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)

    def receipt(self):
        return self.root / 'state' / 'test-receipts' / (self.WORKER + '.json')

    def test_a_worker_unittest_run_writes_a_metadata_receipt(self):
        # docs/specs/worker-mode.md A4: exactly the listed fields, owner-only, in a private folder.
        repo, head = self.worker_repo()
        done = self.run_worker(repo)
        self.assertEqual(done.returncode, 0)
        self.assertIn(b'Ran 2 tests', done.stderr)
        self.assertEqual(oct(self.receipt().stat().st_mode & 0o777), '0o600')
        self.assertEqual(oct(self.receipt().parent.stat().st_mode & 0o777), '0o700')
        data = json.loads(self.receipt().read_text())
        self.assertEqual(set(data), {'v', 'writer', 'id', 'runs'})
        self.assertEqual((data['writer'], data['id'], len(data['runs'])), ('heavy_run', self.WORKER, 1))
        run = data['runs'][0]
        self.assertEqual(set(run), {'head', 'checkout_id', 'at_top', 'extra_env', 'clean_before', 'clean_after', 'modules',
                                    'exit', 'passed', 'failed', 'skipped', 'time'})
        identity = __import__('hashlib').sha256(os.fsencode(repo.resolve())).hexdigest()
        self.assertEqual({k: v for k, v in run.items() if k != 'time'},
                         {'head': head, 'checkout_id': identity, 'at_top': True, 'extra_env': False,
                          'clean_before': True, 'clean_after': True,
                          'modules': ['tests.test_x'], 'exit': 0, 'passed': 1, 'failed': 0, 'skipped': 1})
        self.assertNotIn(str(repo), self.receipt().read_text())

    def test_a_failing_or_dirty_run_is_recorded_as_such_and_keeps_its_exit_code(self):
        repo, _ = self.worker_repo('self.fail("synthetic")')
        done = self.run_worker(repo)
        self.assertEqual(done.returncode, 1)
        self.assertIn(b'FAILED (failures=1, skipped=1)', done.stderr)
        (repo / 'untracked.txt').write_text('synthetic')
        self.run_worker(repo)
        runs = json.loads(self.receipt().read_text())['runs']
        self.assertEqual([(r['exit'], r['failed'], r['clean_before'], r['clean_after']) for r in runs],
                         [(1, 1, True, True), (1, 1, False, False)])

    def test_a_setup_error_that_runs_no_test_is_recorded_as_a_failed_run(self):
        # Negative evidence (review round 1 of pull request 535): "Ran 0 tests" with an error parses as no summary, and
        # is still recorded as a failure, so it hides any earlier pass at the same head.
        repo, _ = self.worker_repo(module='import unittest\nclass Target(unittest.TestCase):\n'
                                          '    @classmethod\n    def setUpClass(cls):\n        raise RuntimeError("synthetic")\n'
                                          '    def test_runs(self):\n        pass\n')
        done = self.run_worker(repo)
        self.assertIn(done.returncode, (1, 5))
        self.assertIn(b'Ran 0 tests', done.stderr)
        run = json.loads(self.receipt().read_text())['runs'][-1]
        self.assertEqual((run['exit'], run['passed'], run['failed'], run['skipped']), (done.returncode, 0, 1, 0))

    def test_a_run_records_whether_it_ran_at_the_top_level_and_with_extra_environment(self):
        # Review round 2 of pull request 535: two booleans only, never the folder or a name.
        repo, _ = self.worker_repo()
        self.run_worker(repo, options=('--pass-env', 'FNL_SYNTHETIC_SETTING'))
        self.run_worker(repo, cwd=repo / 'tests')
        runs = json.loads(self.receipt().read_text())['runs']
        self.assertEqual([(r['at_top'], r['extra_env']) for r in runs], [(True, True), (False, False)])
        self.assertNotIn('FNL_SYNTHETIC_SETTING', self.receipt().read_text())

    def test_a_copy_that_outlives_its_grace_writes_no_receipt_and_keeps_the_exit_code(self):
        repo, _ = self.worker_repo()
        started = time.monotonic()
        done = self.run_worker(repo, patch='h.COPY_GRACE = 0.1; h.copy_stderr = lambda stream, tail, finished: '
                                           '(__import__("time").sleep(30), finished.append(True)); ')
        self.assertEqual(done.returncode, 0)
        self.assertLess(time.monotonic() - started, 25)
        self.assertFalse(self.receipt().exists())

    def test_no_receipt_when_the_capture_did_not_finish(self):
        repo, _ = self.worker_repo()
        done = self.run_worker(repo, patch='h.copy_stderr = lambda stream, tail, finished: None; ')
        self.assertEqual(done.returncode, 0)
        self.assertFalse(self.receipt().exists())

    def test_stderr_copy_retries_short_and_blocked_writes_and_stops_on_a_closed_sink(self):
        with mock.patch.object(heavy.os, 'write', side_effect=[2, BlockingIOError(), 3]) as write, \
                mock.patch.object(heavy.select, 'select') as wait:
            self.assertTrue(heavy.write_stderr(memoryview(b'abcde')))
        self.assertEqual([bytes(c.args[1]) for c in write.call_args_list], [b'abcde', b'cde', b'cde'])
        self.assertEqual(wait.call_count, 2)
        with mock.patch.object(heavy.os, 'write', side_effect=BrokenPipeError()), \
                mock.patch.object(heavy.select, 'select'):
            self.assertFalse(heavy.write_stderr(memoryview(b'abc')))

    def test_stderr_copy_drains_to_the_end_after_the_sink_closes(self):
        read, write = os.pipe()
        os.write(write, b'one\ntwo\n')
        os.close(write)
        tail, finished = bytearray(), []
        with os.fdopen(read, 'rb') as stream, mock.patch.object(heavy, 'write_stderr', return_value=False) as sink:
            heavy.copy_stderr(stream, tail, finished)
        self.assertEqual((bytes(tail), finished), (b'one\ntwo\n', [True]))
        self.assertEqual(sink.call_count, 1)
        tail, finished = bytearray(), []
        heavy.copy_stderr(types.SimpleNamespace(fileno=lambda: -1), tail, finished)  # a read error is no capture
        self.assertEqual(finished, [])

    def test_no_receipt_outside_worker_mode_or_for_another_command(self):
        repo, _ = self.worker_repo()
        self.assertEqual(self.run_worker(repo, False).returncode, 0)
        self.assertEqual(self.run_worker(repo, True, sys.executable, '-c', 'pass').returncode, 0)
        self.assertFalse(self.receipt().parent.exists())

    def test_a_failed_receipt_write_changes_neither_exit_code_nor_output(self):
        repo, _ = self.worker_repo()
        quiet = self.run_worker(repo, False)
        (self.root / 'state').mkdir(mode=0o700, exist_ok=True)
        (self.root / 'state' / 'test-receipts').write_text('not a folder')
        done = self.run_worker(repo, options=('--again', 'exercise dispatch receipt failure'))
        self.assertEqual(done.returncode, 0)
        timing = lambda text: __import__('re').sub(rb'in [0-9.]+s', b'in Ts', text)
        self.assertEqual((done.stdout, timing(done.stderr)), (quiet.stdout, timing(quiet.stderr)))

    def test_unittest_summaries_parse_only_when_consistent(self):
        for tail, want in [(b'Ran 3 tests in 0.1s\n\nOK\n', (3, 0, 0)),
                           (b'Ran 3 tests in 0.1s\n\nOK (skipped=1)\n', (2, 0, 1)),
                           (b'Ran 4 tests in 0.1s\n\nFAILED (failures=1, errors=1, skipped=1)\n', (1, 2, 1)),
                           (b'Ran 1 test in 0.1s\n\nFAILED (unexpected successes=1)\n', (0, 1, 0)),
                           # Code round 2 B1, security round 2 B1 of PR 557: an expected failure is not a pass.
                           (b'Ran 1 test in 0.1s\n\nOK (expected failures=1)\n', (0, 0, 0)),
                           (b'Ran 2 tests in 0.1s\n\nOK (expected failures=1)\n', (1, 0, 0)),
                           (b'Ran 3 tests in 0.1s\n\nOK (skipped=1, expected failures=1)\n', (1, 0, 1)),
                           (b'Ran 1 test in 0.1s\n\nOK (skipped=1, expected failures=1)\n', None),
                           (b'Ran 1 test in 0.1s\n\nOK (failures=1)\n', None),
                           (b'Ran 1 test in 0.1s\n\nFAILED (failures=2)\n', None),
                           (b'Ran 1 test in 0.1s\n\nFAILED (other=1)\n', None),
                           (b'OK\n', None), (b'', None),
                           # Review round 2 of pull request 535: one coherent pair, nothing else.
                           (b'Ran 3 tests in 0.1s\n\nOK (skipped=3)\nOK\n', None),
                           (b'OK\nRan 3 tests in 0.1s\n\nOK\n', None),
                           (b'Ran 1 test in 0.1s\n\nOK\nRan 1 test in 0.1s\n\nOK\n', None),
                           (b'Ran 2 tests in 0.1s\nOK\n', None),
                           (b'Ran 2 tests in 0.1s\r\n\r\nOK (skipped=1)\r\n', (1, 0, 1))]:
            with self.subTest(tail=tail):
                self.assertEqual(heavy.test_counts(tail), want)

    def test_detach_is_found_after_global_options_and_not_in_the_container_command(self):
        for command in (['docker', 'compose', '-f', 'fixture.yml', 'up', '-d'],
                        ['docker-compose', '-f', 'fixture.yml', 'up', '--detach'],
                        ['docker', '--context', 'fixture', 'run', '-d', 'image'],
                        ['docker', 'run', '--name', 'x', '-e', 'A=1', '-d', 'image'],
                        ['docker', 'compose', 'up', 'web', '-d'],
                        ['docker', 'run', '--pids-limit', '64', '-d', 'nginx'],
                        ['docker', 'run', '--memory-reservation', '1g', '--detach', 'nginx'],
                        ['docker', 'run', '--some-future-option', 'x', 'image'],
                        ['docker', 'run', '--detach=1', 'image'], ['docker', 'run', '--detach=T', 'image'],
                        ['docker', 'compose', 'up', '--detach=TRUE'], ['docker-compose', 'up', '--detach=True'],
                        ['docker', 'compose', 'up', '--wait'], ['docker-compose', 'up', '--wait'],
                        ['docker', 'compose', 'up', '--wait=true'], ['docker', 'run', '-d=maybe', 'image']):
            self.assertTrue(heavy.detached(command), command)
        for command in (['docker', 'run', 'image', 'command', '-d'],
                        ['docker', 'run', '-e', 'A=-d', 'image'],
                        ['docker', 'compose', 'run', 'web', 'tool', '-d'],
                        ['docker', 'compose', '-f', 'fixture.yml', 'up'],
                        ['docker', 'ps', '-d'], ['docker', 'run', '--detach=false', 'image'],
                        ['docker', 'compose', 'up', '--detach=0'], ['docker', 'compose', 'up', '--wait=false']):
            self.assertFalse(heavy.detached(command), command)

    def test_child_gets_only_allowlisted_names_plus_requested_ones(self):
        names = self.root / 'names'
        code = 'import os; open(%r, "w").write(",".join(sorted(os.environ)))' % str(names)
        extra = {'FNL_TEST_PASS': 'x', 'FNL_TEST_OTHER': 'y', 'HOME': str(self.home), 'LANG': 'C'}
        with mock.patch.dict(os.environ, extra):
            self.assertEqual(self.run_cli('run', '--pass-env', 'FNL_TEST_PASS', '--', sys.executable, '-c', code)[0], 0)
        got = set(names.read_text().split(','))
        self.assertIn('FNL_TEST_PASS', got)
        self.assertNotIn('FNL_TEST_OTHER', got)
        self.assertEqual(self.run_cli('run', '--pass-env', 'GIT_DIR', '--', sys.executable, '-c', 'pass')[0], 2)

    def test_unit_test_minimum_override_is_scoped_and_bounded(self):
        config = self.root / 'host.md'
        config.write_text('## Heavy jobs\n- Unit test memory minimum GB: 1.25\n'
                          '- Unit test memory minimum GB: 0\n- Unit test memory minimum GB: 5\n'
                          '## Other\n- Unit test memory minimum GB: 3\n')
        self.assertEqual(heavy.limits()['unit_test_memory_gb'], 1.25)
        self.assertEqual(heavy.limits()['memory_gb'], 4.0)
        self.free = 1.0
        code, _, err = self.run_cli('run', '--wait-seconds', '0.06', '--',
                                    'python3', '-m', 'unittest', 'tests.test_one')
        self.assertEqual(code, 75)
        self.assertIn('memory minimum', err)

    def test_label_is_bounded_and_plain(self):
        for label in ('x' * 41, 'a/b', ''):
            self.assertEqual(self.run_cli('run', '--label', label, '--', sys.executable, '-c', 'pass')[0], 2, label)

    def test_config_section_sets_limits_and_bad_values_fall_back(self):
        (self.root / 'host.md').write_text('## Heavy jobs\n- Load limit: 3\n- Memory minimum GB: 99999\n- Wait cap minutes: 5\n- Max job minutes: 30\n'
                                           '- Memory window seconds: 0\n- Swap-out limit MB per second: 99999\n')
        os.chmod(self.root / 'host.md', 0o600)
        limits = heavy.limits()
        self.assertEqual((limits['load'], limits['memory_gb'], limits['wait_minutes'], limits['max_minutes']), (3.0, 4.0, 5.0, 30.0))
        self.assertEqual((limits['memory_window_seconds'], limits['swapout_mb_per_second']), (0.01, 5.0))  # a zero window is refused
        (self.root / 'host.md').write_text('## Heavy jobs\n- Memory window seconds: 30\n- Swap-out limit MB per second: 2.5\n')
        limits = heavy.limits()
        self.assertEqual((limits['memory_window_seconds'], limits['swapout_mb_per_second']), (30.0, 2.5))
        (self.root / 'host.md').write_text('## Heavy jobs\n- Load limit: 3\n')
        self.load = 4.0
        self.assertEqual(self.run_cli('run', '--wait-seconds', '0.1', '--', sys.executable, '-c', 'pass')[0], 75)

    def test_status_prints_nothing_from_the_environment(self):
        with mock.patch.dict(os.environ, {'FNL_TEST_SECRET': 'do-not-print'}):
            out = self.run_cli('status')
        self.assertNotIn('FNL_TEST_SECRET', ''.join(out[1:]))


class SlotProcesses(HeavyRunBase):
    """Real wrappers of several repositories on one temporary lock folder, driven by files, never by timing."""
    aged = ('actual_source = h.source; '
            'h.source = lambda *a, **k: dict((d := actual_source(*a, **k)), started=d["started"] - 90); ')

    def repo(self, name, main=None):
        path = self.home / name
        command = ['git', '-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com']
        if main is None:
            commands = [(*command, 'init', '-q', str(path)),
                        (*command, '-C', str(path), 'commit', '-qm', 'Create fixture', '--allow-empty')]
        else:
            commands = [(*command, '-C', str(main), 'worktree', 'add', '-q', '--detach', str(path))]
        for argv in commands:
            subprocess.run(argv, env={'PATH': os.defpath}, capture_output=True, check=True)
        return path

    def start(self, name, repo, *, free=16, light=False, setup='', command=None, age=True, wait=25,
              limit=('--max-seconds', '30')):
        ready, release = self.root / (name + '.ready'), self.root / (name + '.release')
        if command is None:
            command = ('import time; from pathlib import Path; Path(%r).touch(); '
                       'exec("while not Path(%r).exists(): time.sleep(0.01)")' % (str(ready), str(release)))
        stderr = self.root / (name + '.stderr')
        with stderr.open('w') as stream:
            wrapper = self.spawn('run', '--label', name, '--wait-seconds', str(wait), *limit, '--',
                                 sys.executable, '-c', command, cwd=repo, wait_held=False, light=light, stderr=stream,
                                 setup=('h.read_free_gb = lambda: %r; h.REPORT_SECONDS = 0.05; '
                                        'h.process_age = lambda pid: 120; ' % free)
                                 + (self.aged if age else '') + setup)

        def release_command():
            release.touch()
            if wrapper.poll() is None:
                try:
                    wrapper.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    wrapper.terminate()

        self.addCleanup(release_command)
        return wrapper, ready, release, stderr

    def running(self, job, lock_name):
        wrapper, ready, _, stderr = job
        self.wait_for(lambda: ready.exists() or wrapper.poll() is not None, lambda: stderr.read_text().splitlines()[-3:])
        self.assertTrue(ready.exists(), stderr.read_text())
        lock = self.root / lock_name

        def published():
            try:
                data = json.loads(lock.read_text())
                return data['pid'] == wrapper.pid
            except (FileNotFoundError, ValueError):
                return False

        self.wait_for(published, 'holder record not published for ' + lock_name)

    def waiting(self, job, reason):
        wrapper, ready, _, stderr = job
        self.wait_for(lambda: reason in stderr.read_text() or wrapper.poll() is not None or ready.exists(), reason)
        self.assertIn(reason, stderr.read_text())
        self.assertFalse(ready.exists())

    def finish(self, job):
        job[2].touch()
        self.assertEqual(job[0].wait(timeout=10), 0, job[3].read_text())


class HeavyMemorySlotsTest(SlotProcesses):
    def test_different_repositories_overlap_at_the_memory_floor(self):
        one, two = self.repo('one'), self.repo('two')
        first = self.start('first', one)
        self.running(first, 'heavy.lock')
        second = self.start('second', two, free=12)
        self.running(second, 'heavy-2.lock')
        self.assertIsNone(first[0].poll())
        with mock.patch.object(heavy, 'process_age', return_value=120):
            code, out, _ = self.run_cli('status')
        self.assertEqual(code, 0)
        self.assertIn('heavy lock: held\n  label: first\n', out)
        self.assertIn('second heavy lock: held\n  label: second\n', out)
        self.finish(second)
        self.finish(first)

    def test_second_waits_for_the_memory_floor_and_for_the_higher_configured_minimum(self):
        one, two = self.repo('one'), self.repo('two')
        for free, floor in ((11, 12), (13, 14)):
            with self.subTest(free=free, floor=floor):
                configured = floor if floor > 12 else 3
                (self.root / 'host.md').write_text(f'## Heavy jobs\n- Memory minimum GB: {configured}\n')
                first = self.start('first-%d' % free, one)
                self.running(first, 'heavy.lock')
                # Let the ordinary gate see the earlier reading, then lower it at the second admission check.
                setup = ('actual_check = h.second_job_wait\n'
                         'def check(*a):\n    read = h.read_free_gb\n    h.read_free_gb = lambda: %d\n'
                         '    try: return actual_check(*a)\n    finally: h.read_free_gb = read\n'
                         'h.second_job_wait = check\n' % free)
                second = self.start('second-%d' % free, two, setup=setup)
                reason = 'needs 12.0 GB free memory' if floor == 12 else 'memory minimum 14.0 GB exceeds free memory'
                self.waiting(second, 'second heavy admission: ' + reason)
                self.finish(first)
                self.running(second, 'heavy.lock')
                self.finish(second)

    def test_second_waits_for_the_first_jobs_memory_to_settle(self):
        one, two = self.repo('one'), self.repo('two')
        first = self.start('first', one, age=False)
        self.running(first, 'heavy.lock')
        second = self.start('second', two)
        self.waiting(second, 'second heavy job waits until the other job has run for 60 s')
        self.finish(first)
        self.running(second, 'heavy.lock')
        self.finish(second)

    def test_another_worktree_of_the_same_repository_waits(self):
        repo = self.repo('repo')
        worktree = self.repo('worktree', main=repo)
        first = self.start('first', repo)
        self.running(first, 'heavy.lock')
        second = self.start('second', worktree)
        self.waiting(second, 'second heavy job must be from a different repository')
        self.finish(first)
        self.running(second, 'heavy.lock')
        self.finish(second)

    def test_two_waiters_compete_for_one_second_slot(self):
        one, two, three = (self.repo(name) for name in ('one', 'two', 'three'))
        first = self.start('first', one)
        self.running(first, 'heavy.lock')
        gate = self.root / 'gate'
        start = ('import time; from pathlib import Path; '
                 'exec("while not Path(%r).exists(): time.sleep(0.01)"); ' % str(gate))
        self.addCleanup(gate.touch)
        contenders = [self.start(name, repo, setup=start) for name, repo in (('second', two), ('third', three))]
        gate.touch()
        self.wait_for(lambda: any(job[1].exists() for job in contenders), 'neither waiter started')
        winner = next(job for job in contenders if job[1].exists())
        loser = next(job for job in contenders if job is not winner)
        self.running(winner, 'heavy-2.lock')
        self.waiting(loser, 'the first and second heavy slots are in use')
        self.finish(winner)
        self.running(loser, 'heavy-2.lock')
        self.finish(loser)
        self.finish(first)

    def test_light_starts_beside_whichever_heavy_job_remains(self):
        one, two, three = (self.repo(name) for name in ('one', 'two', 'three'))
        for ended in (0, 1):
            with self.subTest(ended=ended):
                first = self.start('first-%d' % ended, one)
                self.running(first, 'heavy.lock')
                second = self.start('second-%d' % ended, two)
                self.running(second, 'heavy-2.lock')
                jobs = (first, second)
                self.finish(jobs[ended])
                light = self.start('light-%d' % ended, three, light=True)
                self.running(light, 'light-1.lock')
                self.assertIsNone(jobs[1 - ended][0].poll())
                self.finish(light)
                self.finish(jobs[1 - ended])

    def test_primary_ending_before_the_shared_probe_retries_the_primary(self):
        one, two = self.repo('one'), self.repo('two')
        first = self.start('first', one)
        self.running(first, 'heavy.lock')
        reached, proceed = self.root / 'reached', self.root / 'proceed'
        intercept = ('import time\nfrom pathlib import Path\nactual_probe = h.held_exclusively\n'
                     'def probe(fd):\n    Path(%r).touch()\n'
                     '    while not Path(%r).exists(): time.sleep(0.01)\n    return actual_probe(fd)\n'
                     'h.held_exclusively = probe\n' % (str(reached), str(proceed)))
        second = self.start('second', two, setup=intercept)
        self.addCleanup(proceed.touch)
        self.wait_for(reached.exists, 'second waiter did not take the second lock')
        self.assertEqual(heavy.lock_state('heavy-2.lock'), 'held')
        self.finish(first)
        proceed.touch()
        self.running(second, 'heavy.lock')
        self.finish(second)

    def main_pair(self):
        """One start's own descriptors of the main lock, as `run` opens them; returns the one that takes the lock."""
        fd = heavy.open_lock()
        self.addCleanup(os.close, fd)
        twin = heavy.open_twin(fd, heavy.LOCK_NAME)
        self.addCleanup(os.close, twin)
        return twin

    def test_a_start_refused_by_a_main_holder_without_a_record_leaves_the_second_lock_untouched(self):
        # The main holder is still in admission. The other start runs inside that admission, and the holder looks at
        # the second lock at the moment the other start tries to take it, or after its attempt when it never does.
        config, first, other = heavy.limits(), self.main_pair(), self.main_pair()
        actual_wait, actual_try = heavy.primary_wait, heavy.try_exclusive
        looks, refused = [], []

        def admission(*args):
            def attempt(fd):
                taken = actual_try(fd)
                if os.path.samestat(os.fstat(fd), os.stat(self.root / 'heavy-2.lock')):
                    looks.append(actual_wait(*args))
                return taken

            with mock.patch.object(heavy, 'try_exclusive', attempt):
                refused.append(heavy.take_heavy(other, config, None, True))
            return looks[0] if looks else actual_wait(*args)

        (self.root / 'heavy-2.lock').touch(mode=0o600)
        with mock.patch.object(heavy, 'primary_wait', admission):
            admitted = heavy.take_heavy(first, config, None, True)
        self.assertEqual(admitted, (None, None, None), 'the main holder gave way')
        self.assertEqual(looks, [], 'the refused start tried the second lock')
        self.assertEqual(refused, [(heavy.HEAVY_HELD + '; second heavy job needs a valid heavy holder record', 'lock', None)])

    def test_a_start_that_cannot_be_second_still_names_the_state_of_the_second_lock(self):
        config, first, other = heavy.limits(), self.main_pair(), self.main_pair()
        self.assertTrue(heavy.try_exclusive(first))
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], start_new_session=True)
        self.addCleanup(self.stop, child)
        fd, twin = heavy.second_lock_pair()
        self.addCleanup(os.close, fd)
        self.addCleanup(os.close, twin)
        heavy.record(fd, heavy.source('second', ['sleep'], 30, child=child.pid, heavy=True))
        orphan = 'a second heavy job started by a stopped wrapper is still running'
        self.assertEqual(heavy.take_heavy(other, config, None, True), (orphan, 'orphan', None))
        self.assertTrue(heavy.try_exclusive(twin))
        self.assertEqual(heavy.take_heavy(other, config, None, True),
                         ('the first and second heavy slots are in use', 'lock', None))
        (self.root / 'heavy-2.lock').chmod(0o644)
        self.assertEqual(heavy.take_heavy(other, config, None, True), (heavy.HEAVY_HELD, 'lock', None))
        heavy.fcntl.flock(first, heavy.fcntl.LOCK_SH)
        self.assertEqual(heavy.take_heavy(other, config, None, True), (heavy.LIGHT_HELD, 'lock', None))

    def test_a_too_deeply_nested_main_record_reads_as_no_record(self):
        config, first, other = heavy.limits(), self.main_pair(), self.main_pair()
        self.assertTrue(heavy.try_exclusive(first))
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], start_new_session=True)
        self.addCleanup(self.stop, child)
        fd, twin = heavy.second_lock_pair()
        self.addCleanup(os.close, fd)
        self.addCleanup(os.close, twin)
        heavy.record(fd, heavy.source('second', ['sleep'], 30, child=child.pid, heavy=True))
        self.assertTrue(heavy.try_exclusive(twin))
        nested = '[' * 1023
        self.lock_path().write_text(nested)
        decode = json.loads

        def loads(text, *args, **kwargs):
            # Python 3.9 raises this on its own; newer decoders allow more depth than a record can hold.
            if text == nested:
                raise RecursionError
            return decode(text, *args, **kwargs)

        with mock.patch.object(heavy.json, 'loads', loads):
            self.assertEqual(heavy.take_heavy(other, config, None, True),
                             ('the first and second heavy slots are in use', 'lock', None))

    def test_killed_wrappers_keep_either_slot_with_an_inherited_lock_or_live_group_record(self):
        one, two, three = (self.repo(name) for name in ('one', 'two', 'three'))
        for is_second in (False, True):
            for drop in (False, True):
                with self.subTest(second=is_second, descriptors_closed=drop):
                    tag = 'orphan-%d-%d' % (is_second, drop)
                    first = self.start(tag + '-first', one) if is_second else None
                    if first:
                        self.running(first, 'heavy.lock')
                    name = 'heavy-2.lock' if is_second else 'heavy.lock'
                    ready, release = self.root / (tag + '.ready'), self.root / (tag + '.release')
                    command = ('import os, time\nfrom pathlib import Path\n'
                               + ('os.closerange(3, 256)\n' if drop else '')
                               + ('Path(%r).touch()\nwhile not Path(%r).exists(): time.sleep(0.01)\n'
                                  % (str(ready), str(release))))
                    orphan = self.start(tag, two, command=command)
                    self.running(orphan, name)
                    orphan[0].kill()
                    self.assertEqual(orphan[0].wait(timeout=10), -signal.SIGKILL)
                    if first:
                        self.finish(first)
                    self.assertEqual(heavy.lock_state(name), 'free' if drop else 'held')
                    light = self.start(tag + '-light', three, light=True)
                    reasons = {(False, False): 'waiting on lock;', (False, True): 'waiting on orphan;',
                               (True, False): 'light run beside a heavy job needs a valid heavy holder record',
                               (True, True): 'a second heavy job started by a stopped wrapper is still running'}
                    self.waiting(light, reasons[is_second, drop])
                    release.touch()
                    self.running(light, 'light-1.lock')
                    self.finish(light)

    def test_a_light_run_never_starts_beside_a_job_whose_wrapper_is_gone_on_the_linux_path(self):
        # The holder's age reads as valid, as it does when the wrapper dies just after that reading. The exit check
        # must refuse then. On macOS the Linux branch finds no /proc entry, as Linux does for a pid that is gone.
        one, two = self.repo('one'), self.repo('two')
        linux = ('actual_exited = h.mark_process_exited\n'
                 'def exited(pid):\n    kept, h.sys.platform = h.sys.platform, "linux"\n'
                 '    try: return actual_exited(pid)\n    finally: h.sys.platform = kept\n'
                 'h.mark_process_exited = exited\n')
        ready, release = self.root / 'orphan.ready', self.root / 'orphan.release'
        # No wrapper stops this command after a failure, so it also ends when the test's folder is removed.
        orphan = self.start('orphan', one, command=(
            'import time\nfrom pathlib import Path\nPath(%r).touch()\n'
            'while Path(%r).exists() and not Path(%r).exists(): time.sleep(0.01)\n' % (str(ready), str(ready), str(release))))
        self.running(orphan, 'heavy.lock')
        orphan[0].kill()
        self.assertEqual(orphan[0].wait(timeout=10), -signal.SIGKILL)
        self.assertEqual(heavy.lock_state('heavy.lock'), 'held')
        light = self.start('light', two, light=True, setup=linux)
        self.waiting(light, 'light run beside a heavy job needs a valid heavy holder record')
        release.touch()
        self.running(light, 'light-1.lock')
        self.finish(light)

    def test_the_linux_exit_check_tells_a_gone_process_from_an_unreadable_proc(self):
        gone = subprocess.Popen(['true'])
        gone.wait()
        with mock.patch.object(heavy.sys, 'platform', 'linux'):
            self.assertTrue(heavy.mark_process_exited(gone.pid))
            with mock.patch('builtins.open', side_effect=FileNotFoundError):  # /proc is not mounted
                self.assertFalse(heavy.mark_process_exited(os.getpid()))

    def test_unavailable_second_lock_leaves_heavy_admission_on_the_main_lock(self):
        one, two = self.repo('one'), self.repo('two')
        path = self.root / 'heavy-2.lock'
        refuse_write = ('actual_open = h.open_lock\n'
                        'def open_main(name=h.LOCK_NAME):\n'
                        '    if name == h.SECOND_NAME: raise h.Refused("lock location refused")\n'
                        '    return actual_open(name)\nh.open_lock = open_main\n')
        for condition in ('missing', 'unsafe', 'refused'):
            with self.subTest(lock=condition):
                if path.exists():
                    path.unlink()
                if condition != 'missing':
                    path.touch(mode=0o600)
                    if condition == 'unsafe':
                        path.chmod(0o644)
                setup = refuse_write if condition != 'unsafe' else ''
                first = self.start(condition + '-first', one, setup=setup)
                self.running(first, 'heavy.lock')
                second = self.start(condition + '-second', two, setup=setup)
                self.waiting(second, 'waiting on lock;')
                self.finish(first)
                self.running(second, 'heavy.lock')
                self.finish(second)
                light = self.start(condition + '-light', one, light=True, setup=setup)
                if condition == 'unsafe':
                    self.waiting(light, 'the second heavy lock cannot be checked')
                    path.chmod(0o600)
                self.running(light, 'light-1.lock')
                self.finish(light)


class LightPressureFallbackTest(HeavyRunBase):
    def admission(self, free, *, light=True, slots=True, minimum=3, swapped=lambda now: 0,
                  command=('go', 'test', './pkg')):
        self.classify = lambda argv: not light
        self.pressure = None
        clock = [0]
        config = dict(heavy.DEFAULTS, memory_gb=minimum, memory_window_seconds=4)
        sources = dict.fromkeys(config, 'built-in default')
        with mock.patch.object(heavy, 'heavy_limit_details', return_value=(config, {}, sources)), \
                mock.patch.object(heavy, 'slots_usable', return_value=slots), \
                mock.patch.object(heavy, 'read_free_gb', lambda: free(clock[0])), \
                mock.patch.object(heavy, 'read_swapout_bytes', lambda: swapped(clock[0])), \
                mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), \
                mock.patch.object(heavy.time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds)), \
                mock.patch.object(heavy.subprocess, 'Popen', side_effect=OSError) as launch:
            code, _, err = self.run_cli('run', '--wait-seconds', '15', '--', *command, poll='1')
        self.assertEqual(launch.call_count, int(code == 127), err)
        return code, clock[0]

    def test_light_command_uses_the_full_window_even_with_the_exclusive_lock(self):
        for slots in (True, False):
            with self.subTest(slots=slots):
                self.assertEqual(self.admission(lambda now: 4, slots=slots), (127, 4))

    def test_light_command_waits_for_the_larger_minimum_then_the_window(self):
        for minimum in (3, 5):
            with self.subTest(minimum=minimum):
                floor = max(minimum, 4)
                self.assertEqual(self.admission(lambda now: floor - (now < 5), minimum=minimum), (127, 9))

    def test_light_command_keeps_the_swapout_gate(self):
        self.assertEqual(self.admission(lambda now: 4, swapped=lambda now: 10 * 2 ** 20 * min(now, 4)),
                         (127, 6))

    def test_missing_free_estimate_and_heavy_pressure_each_end_after_three_polls(self):
        self.assertEqual(self.admission(lambda now: None), (75, 2))
        self.assertEqual(self.admission(lambda now: 8, light=False), (75, 2))

    def test_plain_unit_test_keeps_its_own_minimum(self):
        self.assertEqual(self.admission(lambda now: 2, command=('python3', '-m', 'unittest', 'tests.one')),
                         (127, 4))


class LightSlotTest(HeavyRunBase):
    """Light runs share slots; held locks are fakes the test process takes itself, readings are injected."""

    def setUp(self):
        super().setUp()
        self.classify = lambda argv: False
        self.held = []

    def take(self, name, mode):
        import fcntl
        fd = os.open(self.root / name, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
        self.held.append(fd)
        self.addCleanup(lambda: self.held.count(fd) and os.close(fd))
        return fd

    def drop(self, fd):
        self.held.remove(fd)
        os.close(fd)

    def light(self, wait='0.1'):
        return self.run_cli('run', '--wait-seconds', wait, '--', sys.executable, '-c', 'pass')

    def classes(self, *options, batch=False):
        """(the class in each holder record, stderr) of a run of a light command with `options`."""
        seen, real = [], heavy.source
        # A wrapper exits after its run; here the test process lives on, and so would a heavy run's waiting mark.
        (self.root / 'heavy-intent.lock').unlink(missing_ok=True)

        def source(*args, **kwargs):
            seen.append('heavy' if kwargs['heavy'] else 'light')
            return real(*args, **kwargs)
        command = (['--batch', *options, '--', 'python3', '-m', 'unittest', 'tests.test_missing'] if batch
                   else [*options, '--', sys.executable, '-c', 'pass'])
        with mock.patch.object(heavy, 'source', source):
            code, _, err = self.run_cli('run', '--wait-seconds', '5', *command)
        self.assertEqual(code, 1 if batch else 0, err)
        return seen, err

    def test_a_light_command_that_asks_for_more_than_15_minutes_is_heavy(self):
        saved = '## Heavy jobs\n- Max job minutes: %d\n'
        each, total = '--max-minutes-each', '--max-minutes'
        cases = (  # saved limit, batch, options, the minutes named when the run is heavy
            (None, False, (), None), (None, False, (total, '15'), None), (None, False, (total, '15.01'), '15.01'),
            (None, False, (total, '80'), '80'), (None, True, (), None), (None, True, (each, '15'), None),
            (None, True, (each, '15.01'), '15.01'), (None, True, (total, '15'), None),
            (None, True, (total, '15.01'), '15.01'),
            (None, True, (total, '80', each, '15'), None),  # a light batch gives way between modules
            (80, False, (), None), (80, True, (), None),  # a saved limit asks for nothing
            (80, False, (total, '15'), None), (80, True, (each, '15'), None),
            (10, False, (total, '15.01'), '15.01'), (10, True, (each, '15.01'), '15.01'))
        for limit, batch, options, minutes in cases:
            with self.subTest(saved=limit, batch=batch, options=options):
                (self.root / 'host.md').write_text(saved % limit if limit else '')
                seen, err = self.classes(*options, batch=batch)
                self.assertEqual(seen, ['heavy' if minutes else 'light'])
                line = ('heavy_run: this run asks for %s minutes, above the 15 minute limit of a light run, so it '
                        'counts as a heavy job\n' % minutes)
                self.assertEqual(err.count('counts as a heavy job'), 1 if minutes else 0)
                self.assertIn(line if minutes else '', err)

    def test_a_run_that_gives_no_time_gets_the_limit_of_its_class(self):
        cases = (  # heavy command, saved limit, options, the minutes the run may take
            (False, None, (), 15), (False, 80, (), 15), (False, 10, (), 10), (False, 10, ('--max-minutes', '12'), 12),
            (True, None, (), 90), (True, 80, (), 80), (True, 10, (), 10), (True, None, ('--max-minutes', '12'), 12))
        for marked, saved, options, minutes in cases:
            for batch in (False, True):
                with self.subTest(heavy=marked, saved=saved, options=options, batch=batch):
                    self.classify = lambda argv: marked
                    (self.root / 'host.md').write_text('## Heavy jobs\n- Max job minutes: %d\n' % saved if saved else '')
                    spans, real = [], heavy.supervise

                    def supervise(child, started, limit, *rest):
                        spans.append(limit - started)
                        return real(child, started, limit, *rest)
                    with mock.patch.object(heavy, 'supervise', supervise):
                        seen, err = self.classes(*(name.replace('minutes', 'minutes-each') if batch else name
                                                   for name in options), batch=batch)
                    self.assertEqual([round(span / 60, 3) for span in spans], [minutes])
                    self.assertEqual(seen, ['heavy' if marked else 'light'])
                    self.assertNotIn('counts as a heavy job', err)

    def test_a_light_run_stopped_by_its_default_names_the_option(self):
        sleep = ('--', sys.executable, '-c', 'import time; time.sleep(30)')
        with mock.patch.object(heavy, 'LIGHT_MINUTES', 0.005):
            code, _, err = self.run_cli('run', '--wait-seconds', '5', *sleep)
            self.assertEqual(code, 124, err)
            self.assertIn('the limit of a light run that gives no time; --max-minutes sets another one', err)
            for options in (('--max-seconds', '0.2'), ('--total-seconds', '0.2')):  # the caller's own limit stopped it
                with self.subTest(options=options):
                    code, _, err = self.run_cli('run', '--wait-seconds', '5', *options, *sleep)
                    self.assertEqual(code, 124, err)
                    self.assertIn('stopped after the maximum run time', err)
                    self.assertNotIn('--max-minutes', err)

    def test_a_command_the_list_marks_heavy_stays_heavy_without_the_line(self):
        self.classify = lambda argv: True
        for options in ((), ('--max-minutes', '15'), ('--max-minutes', '80')):
            with self.subTest(options=options):
                seen, err = self.classes(*options)
                self.assertEqual(seen, ['heavy'])
                self.assertNotIn('counts as a heavy job', err)

    def test_the_help_names_the_limit_of_a_light_run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            heavy.main(['run', '--help'])
        self.assertEqual(' '.join(out.getvalue().split()).count('above 15 the run counts as a heavy job'), 2)

    def test_a_light_child_inherits_only_read_only_lock_and_slot_descriptors(self):
        # Code B2: no writable descriptor of a lock or slot file and no intent descriptor reach the command.
        result = self.lock_descriptors_seen_by_child()
        self.assertIn('heavy.lock', result['files'])
        self.assertIn('light-1.lock', result['files'])
        self.assertIn('heavy-intent.lock', result['files'])
        self.assertEqual(sorted(result['seen']), [['heavy.lock', 'r'], ['light-1.lock', 'r']])

    def test_light_runs_share_slots_up_to_the_limit_and_the_next_waits(self):
        import fcntl
        self.take('heavy.lock', fcntl.LOCK_SH)
        first = self.take('light-1.lock', fcntl.LOCK_EX)
        self.assertEqual(self.light()[0], 0)
        self.take('light-2.lock', fcntl.LOCK_EX)
        self.take('light-3.lock', fcntl.LOCK_EX)
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: all 3 light slots are in use', err)
        self.drop(first)
        self.assertEqual(self.light()[0], 0)

    def test_light_run_waits_for_light_load_memory_and_any_heavy_job(self):
        import fcntl
        for setting, value, reason in (('load', 15.5, 'load 15.5 is above 15.0'), ('load', None, 'load is unreadable'),
                                       ('pressure', 'critical', 'memory pressure is critical')):
            with self.subTest(reason=reason):
                setattr(self, setting, value)
                code, _, err = self.light()
                self.assertEqual(code, 75)
                self.assertIn('no test ran: ' + reason, err)
                self.load, self.pressure = 1.0, 'normal'
        self.load = 15.0
        self.assertEqual(self.light()[0], 0)  # equality is allowed
        for name, reason in (('heavy.lock', 'another heavy job holds the lock'),
                             ('heavy-intent.lock', 'a heavy job is waiting for the lock')):
            with self.subTest(reason=reason):
                fd = self.take(name, fcntl.LOCK_EX)
                code, _, err = self.light()
                self.assertEqual(code, 75)
                self.assertIn('no test ran: ' + reason, err)
                self.drop(fd)
        self.assertEqual(self.light()[0], 0)

    def test_heavy_run_waits_for_light_slots_and_their_orphans(self):
        import fcntl
        self.classify = lambda argv: True
        shared = self.take('heavy.lock', fcntl.LOCK_SH)
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: light runs still hold their slots', err)
        self.drop(shared)
        worker = subprocess.Popen(['sleep', '30'], start_new_session=True)
        self.addCleanup(self.stop, worker)
        now = int(time.time())
        slot = self.root / 'light-2.lock'
        slot.write_text(json.dumps({'v': 1, 'pid': os.getpid(), 'child': worker.pid, 'started': now,
                                    'deadline': now + 60, 'label': 'orphan'}) + '\n')
        slot.chmod(0o600)
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: a light run started by a stopped wrapper', err)
        self.stop(worker)
        self.assertEqual(self.light()[0], 0)

    def test_light_run_waits_while_a_heavy_orphan_runs_and_skips_its_own_orphaned_slot(self):
        worker = subprocess.Popen(['sleep', '30'], start_new_session=True)
        self.addCleanup(self.stop, worker)
        now = int(time.time())
        orphan = json.dumps({'v': 1, 'pid': os.getpid(), 'child': worker.pid, 'started': now,
                             'deadline': now + 60, 'label': 'orphan'}) + '\n'
        self.lock_path().write_text(orphan)
        self.lock_path().chmod(0o600)
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: a heavy job started by a stopped wrapper', err)
        self.lock_path().write_text('')
        for index in (1, 2, 3):
            path = self.root / ('light-%d.lock' % index)
            path.write_text(orphan)
            path.chmod(0o600)
        code, _, err = self.light()
        self.assertIn('no test ran: all 3 light slots are in use', err)
        (self.root / 'light-3.lock').write_text('')
        self.assertEqual(self.light()[0], 0)

    def test_a_waiting_heavy_job_blocks_new_light_runs_then_starts_alone_after_they_drain(self):
        import fcntl
        shared = self.take('heavy.lock', fcntl.LOCK_SH)
        waiter = self.spawn('run', '--wait-seconds', '20', '--', sys.executable, '-c', 'pass', wait_held=False)
        for _ in range(250):
            if heavy.intent_state() == 'held':
                break
            time.sleep(0.02)
        self.assertEqual(heavy.intent_state(), 'held')
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: a heavy job is waiting for the lock', err)
        self.assertIsNone(waiter.poll())
        self.drop(shared)
        self.assertEqual(waiter.wait(timeout=20), 0)
        self.assertEqual(heavy.intent_state(), 'free')

    def test_light_run_records_itself_in_its_slot_and_its_child_gets_only_read_only_lock_descriptors(self):
        import fcntl
        seen = {}
        child = mock.Mock(pid=4242)

        def launch(*_args, **kwargs):
            seen['modes'] = [fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE for fd in kwargs['pass_fds']]
            return child

        def poll():
            seen['lock'] = self.lock_path().read_bytes()
            seen['slot'] = (self.root / 'light-1.lock').read_bytes()
            return 0

        child.poll.side_effect = poll
        with mock.patch.object(heavy.subprocess, 'Popen', side_effect=launch) as start, \
                mock.patch.object(heavy, 'group_alive', return_value=False), mock.patch.object(heavy.signal, 'signal'):
            self.assertEqual(self.run_cli('run', '--label', 'lighty', '--', 'python3', '-m', 'unittest', 'tests.x')[0], 0)
        self.assertEqual(seen['modes'], [os.O_RDONLY, os.O_RDONLY])
        self.assertIs(start.call_args.kwargs['close_fds'], True)
        self.assertEqual(seen['lock'], b'')
        self.assertEqual(json.loads(seen['slot'])['label'], 'lighty')
        self.assertEqual((self.root / 'light-1.lock').read_bytes(), b'')

    def refuse_creating(self, name):
        """The sandbox's view: `name` does not exist and cannot be created."""
        real = heavy.open_lock

        def open_lock(lock=heavy.LOCK_NAME):
            if lock == name:
                raise heavy.Refused('lock location refused')
            return real(lock)
        patcher = mock.patch.object(heavy, 'open_lock', open_lock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_refused_slot_files_fall_back_to_the_exclusive_lock(self):
        import fcntl
        self.refuse_creating('light-2.lock')
        shared = self.take('heavy.lock', fcntl.LOCK_SH)
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('light slots unavailable', err)
        self.assertIn('no test ran: light runs still hold their slots', err)
        self.drop(shared)
        self.assertEqual(self.light()[0], 0)

    def test_a_slot_that_exists_but_cannot_be_checked_blocks_exclusive_admission(self):
        # Code B3: an existing slot file the wrapper may not open could hide a live group; a missing one is free.
        for make in (lambda path: path.symlink_to(self.root / 'elsewhere'),
                     lambda path: (path.write_text('{}'), path.chmod(0o644))):
            with self.subTest(make=make):
                path = self.root / 'light-2.lock'
                make(path)
                code, _, err = self.light()  # refused slot file: the light command falls back to the exclusive lock
                self.assertEqual(code, 75)
                self.assertIn('light slots unavailable', err)
                self.assertIn('no test ran: a light slot record cannot be checked', err)
                self.classify = lambda argv: True
                code, _, err = self.light()
                self.assertIn('no test ran: a light slot record cannot be checked', err)
                self.classify = lambda argv: False
                path.unlink()
        self.refuse_creating('light-2.lock')
        self.assertEqual(self.light()[0], 0)

    def test_a_fallback_light_command_still_waits_for_the_light_load(self):
        # Code B6 (a): the fallback serializes light work; it does not skip the light-load gate.
        self.refuse_creating('heavy-intent.lock')
        self.load = 20.0
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('light slots unavailable', err)
        self.assertIn('no test ran: load 20.0 is above 15.0', err)
        self.load = 15.0
        self.assertEqual(self.light()[0], 0)

    def test_any_positive_light_load_is_kept_and_clamped_to_the_load_limit(self):
        # Code B6 (b).
        config = self.root / 'host.md'
        config.write_text('## Heavy jobs\n- Light load: 300\n')
        config.chmod(0o600)
        self.assertEqual(heavy.limits()['light_load'], 300.0)
        self.load = 26.0
        code, _, err = self.light()
        self.assertIn('no test ran: load 26.0 is above 25.0', err)
        self.load = 25.0
        self.assertEqual(self.light()[0], 0)

    def test_a_heavy_waiter_arriving_during_a_light_admission_is_not_passed(self):
        # Code B1 (a): a heavy waiter tries to register in the middle of a light run's admission.
        import fcntl
        waiter = os.open(self.root / 'heavy-intent.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, waiter)
        real, calls = heavy.previous_group_running, []

        def previous_group_running(fd, **options):
            if not calls:
                heavy.announce_waiting(waiter)
            calls.append(fd)
            return real(fd, **options)

        def registered():
            probe = os.open(self.root / 'heavy-intent.lock', os.O_RDWR)
            try:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            finally:
                os.close(probe)
            return False

        with mock.patch.object(heavy, 'previous_group_running', previous_group_running):
            code = self.light()[0]
        self.assertTrue(calls)
        if registered():
            self.assertNotEqual(code, 0)  # never admitted past a registered heavy waiter
        else:
            self.assertEqual(code, 0)
        heavy.announce_waiting(waiter)  # the waiter registers right after the admission ends
        self.assertTrue(registered())
        code, _, err = self.light()
        self.assertIn('no test ran: a heavy job is waiting for the lock', err)

    def test_with_two_heavy_waiters_light_runs_wait_until_both_are_gone(self):
        # Code B1 (b): every heavy waiter is represented, so the second still blocks after the first leaves.
        waiters = [os.open(self.root / 'heavy-intent.lock', os.O_RDWR | os.O_CREAT, 0o600) for _ in range(2)]
        for fd in waiters:
            heavy.announce_waiting(fd)
        os.close(waiters[0])  # the first starts or gives up
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: a heavy job is waiting for the lock', err)
        self.assertIn('heavy job waiting: yes', self.run_cli('status')[1])
        os.close(waiters[1])
        code, _, err = self.light()
        self.assertTrue(quiet(err).startswith('no test ran: a heavy job is waiting for the lock'), err)  # their mark is current
        later = time.monotonic_ns() + heavy.PENDING_NS
        with mock.patch.object(heavy.time, 'monotonic_ns', lambda: later):
            self.assertEqual(self.light()[0], 0)

    def test_a_heavy_waiter_whose_registration_collides_retries_before_another_light_passes(self):
        # Code B1 (round 2): the waiter tries while a light admission holds the intent lock exclusively; the next
        # light admission must not get in between that admission's end and the waiter's next try.
        import fcntl
        admitting = self.take('heavy-intent.lock', fcntl.LOCK_EX)
        waiter = os.open(self.root / 'heavy-intent.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, waiter)
        pauses = []

        def pause(seconds):
            pauses.append(seconds)
            if admitting in self.held:
                self.drop(admitting)  # the first light admission ends

        with mock.patch.object(heavy.time, 'sleep', pause):
            heavy.announce_waiting(waiter, until=time.monotonic() + 60)
        self.assertEqual(pauses, [heavy.REGISTER_PAUSE])  # retried at once, not after a poll
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: a heavy job is waiting for the lock', err)

    def test_a_heavy_waiter_that_cannot_write_its_mark_retries_without_a_pause(self):
        # Code B1 (round 4): with no mark there is no reservation, so the waiter never leaves a gap between tries.
        import fcntl
        admitting = self.take('heavy-intent.lock', fcntl.LOCK_EX)
        waiter = os.open(self.root / 'heavy-intent.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, waiter)
        pauses = []

        def pause(seconds):
            pauses.append(seconds)
            if admitting in self.held:
                self.drop(admitting)

        with mock.patch.object(heavy.os, 'pwrite', side_effect=OSError('synthetic write error')), \
                mock.patch.object(heavy.time, 'sleep', pause):
            heavy.announce_waiting(waiter, until=time.monotonic() + 60)
        self.assertEqual(pauses, [0])

    def test_the_pending_mark_holds_while_its_waiter_lives_and_fails_closed(self):
        # Code B1 (round 4): a mark lasts until its wrapper exits or its wait cap passes; a mark that cannot be read,
        # or a fresh one that is not whole, keeps light admissions out.
        intent = os.open(self.root / 'heavy-intent.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, intent)
        self.assertFalse(heavy.heavy_pending(intent))  # empty: no heavy waiter
        later = time.monotonic() + 600
        self.assertTrue(heavy.mark_pending(intent, later))
        self.assertTrue(heavy.heavy_pending(intent))
        past = int((later + 1) * 10 ** 9)
        with mock.patch.object(heavy.time, 'monotonic_ns', lambda: past):
            self.assertFalse(heavy.heavy_pending(intent))  # its wait cap passed
        with mock.patch.object(heavy.os, 'kill', side_effect=ProcessLookupError):
            self.assertFalse(heavy.heavy_pending(intent))  # its wrapper is gone
        # A write cut short: the rest of the record is not a mark (the old bytes would complete one naming pid 1234).
        os.pwrite(intent, b'0000001234 0000'.ljust(heavy.MARK_LEN, b'\0'), 0)
        self.assertTrue(heavy.heavy_pending(intent))  # cut short a moment ago
        os.utime(self.root / 'heavy-intent.lock', ns=(0, 0))
        self.assertFalse(heavy.heavy_pending(intent))  # old leftover: not a waiter
        with mock.patch.object(heavy.os, 'pread', side_effect=OSError('synthetic read error')):
            self.assertTrue(heavy.heavy_pending(intent))

    def test_linux_pending_mark_checks_the_state_of_an_existing_pid(self):
        now = time.monotonic_ns()
        mark = heavy.MARK % (os.getpid(), now + heavy.PENDING_NS)
        with mock.patch.object(heavy, 'sys', types.SimpleNamespace(platform='linux')):
            for state, live in ((b'S', True), (b'Z', False), (b'X', False)):
                with self.subTest(state=state), mock.patch.object(
                        heavy, 'open', mock.mock_open(read_data=b'123 (name) Z text) ' + state + b' 1 2'), create=True):
                    self.assertEqual(heavy.mark_live(mark, now), live)
            with mock.patch.object(heavy, 'open', side_effect=PermissionError, create=True):
                self.assertTrue(heavy.mark_live(mark, now))

    @mock.patch.object(heavy, 'mark_process_exited', lambda _pid: False)
    def test_a_heavy_waiter_that_leaves_does_not_erase_another_waiters_mark(self):
        # Code B1 (round 4 retry): each waiter writes its own record, so a second waiter that exits or gives up leaves
        # the first one's mark in place.
        intent = os.open(self.root / 'heavy-intent.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, intent)
        later = time.monotonic() + 600
        first = heavy.MARK % (424242, int(later * 10 ** 9))
        os.pwrite(intent, first, 0)

        def alive(pid, signal):  # the synthetic first waiter is a live process
            if pid != 424242:
                return os.kill(pid, signal)
        with mock.patch.object(heavy.os, 'kill', alive):
            self.assertTrue(heavy.mark_pending(intent, later))  # this process: the second waiter
        self.assertEqual(os.pread(intent, heavy.MARK_LEN, 0), first)
        self.assertEqual(os.pread(intent, heavy.MARK_LEN, heavy.MARK_LEN)[:11], b'%010d ' % os.getpid())

        def kill(pid, signal):
            if pid == os.getpid():
                raise ProcessLookupError  # the second waiter is gone
        with mock.patch.object(heavy.os, 'kill', kill):
            self.assertTrue(heavy.heavy_pending(intent))  # the first still waits
        with mock.patch.object(heavy.os, 'kill', side_effect=ProcessLookupError):
            self.assertFalse(heavy.heavy_pending(intent))

    def test_a_light_admission_during_a_heavy_waiters_retry_pause_does_not_start(self):
        # Code B1 (round 3): the first light admission ends during the waiter's pause and a second light admission
        # takes the intent lock before the waiter's next try; the waiter's pending mark must keep it out.
        import fcntl
        admitting = self.take('heavy-intent.lock', fcntl.LOCK_EX)
        waiter = os.open(self.root / 'heavy-intent.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, waiter)
        competitor = []

        def pause(_seconds):
            if admitting in self.held:
                self.drop(admitting)  # the first light admission ends
                # A second one contends before the waiter retries; without the memory gates its 0.01 s wait is not
                # spent in the memory window's first poll, so the pending mark is what it meets.
                with mock.patch.object(heavy, 'memory_gates_available', lambda: False):
                    competitor.append(self.light(wait='0.01'))

        with mock.patch.object(heavy.time, 'sleep', pause):
            heavy.announce_waiting(waiter, until=time.monotonic() + 60)
        code, _, err = competitor[0]
        self.assertEqual(code, 75)
        self.assertTrue(quiet(err).startswith('no test ran: a heavy job is waiting for the lock'), err)

    def test_a_slot_held_above_a_lowered_limit_counts_against_it(self):
        # Code B10: slot 2 is still held from a higher limit; with the limit lowered to 1 a fresh light run waits.
        import fcntl
        config = self.root / 'host.md'
        config.write_text('## Heavy jobs\n- Light slots: 1\n')
        config.chmod(0o600)
        second = self.take('light-2.lock', fcntl.LOCK_EX)
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: all 1 light slots are in use', err)
        self.drop(second)
        self.assertEqual(self.light()[0], 0)

    def test_a_nonempty_slot_record_that_cannot_be_validated_is_held(self):
        # Code B3: an interrupted or short publication leaves a partial record; only an empty one is free, and a
        # partial one is free only when the group its complete `child` field names is gone.
        worker = subprocess.Popen(['sleep', '30'], start_new_session=True)
        self.addCleanup(self.stop, worker)
        gone = subprocess.Popen(['true'], start_new_session=True)
        gone.wait()
        slot = self.root / 'light-2.lock'
        for raw, held in ((b'{"v":1,"pid":', True), (b'\xff\xfe', True), (b'{"v":1,"pid":1,"child":null,', True),
                          (b'{"v":1,"pid":1,"child":%d,"sta' % worker.pid, True),
                          (b'{"v":1,"pid":1,"child":%d,"sta' % gone.pid, False), (b'', False)):
            with self.subTest(raw=raw):
                slot.write_bytes(raw)
                slot.chmod(0o600)
                self.assertEqual(heavy.slot_busy(2), held)
                self.classify = lambda argv: True
                code, _, err = self.light()
                self.classify = lambda argv: False
                if held:
                    self.assertEqual(code, 75)
                    self.assertIn('no test ran: a light run started by a stopped wrapper', err)
                else:
                    self.assertEqual(code, 0, err)

    def test_a_short_write_of_a_record_is_completed(self):
        # Code B3: publication checks the written length and writes the rest.
        fd = os.open(self.root / 'light-1.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        real, calls = os.pwrite, []

        def short(handle, data, offset):
            calls.append(len(data))
            return real(handle, data[:5] if len(calls) == 1 else data, offset)

        data = heavy.source('short', ['python3'], 60, child=4242, now=1000)
        with mock.patch.object(heavy.os, 'pwrite', short):
            heavy.record(fd, data)
        self.assertGreater(len(calls), 1)
        self.assertEqual(heavy.read_record(fd), data)

    def test_light_limits_come_from_the_host_config_and_bad_values_fall_back(self):
        config = self.root / 'host.md'
        config.write_text('## Heavy jobs\n- Light slots: 2\n- Light load: 5.5\n')
        config.chmod(0o600)
        self.assertEqual((heavy.limits()['light_slots'], heavy.limits()['light_load']), (2, 5.5))
        for slots, load in (('7', '0'), ('2.5', '-1'), ('0', 'many'), ('x', '0.000')):
            with self.subTest(slots=slots, load=load):
                config.write_text('## Heavy jobs\n- Light slots: %s\n- Light load: %s\n' % (slots, load))
                self.assertEqual((heavy.limits()['light_slots'], heavy.limits()['light_load']), (3, 15.0))
        for load, kept in (('0.0001', 0.0001), ('1000000', 1000000.0)):
            with self.subTest(load=load):
                config.write_text('## Heavy jobs\n- Light load: %s\n' % load)
                self.assertEqual(heavy.limits()['light_load'], kept)
        config.write_text('## Heavy jobs\n- Light slots: 1\n- Light load: 5\n')
        import fcntl
        self.take('light-1.lock', fcntl.LOCK_EX)
        self.assertTrue(quiet(self.light()[2]).startswith(
            'no test ran: all 1 light slots are in use (host config line 2)'))
        self.load = 6.0
        self.assertTrue(quiet(self.light()[2]).startswith('no test ran: load 6.0 is above 5.0 (host config line 3)'))

    def test_light_load_never_exceeds_the_load_limit(self):
        config = self.root / 'host.md'
        config.write_text('## Heavy jobs\n- Load limit: 10\n- Light load: 15\n')
        config.chmod(0o600)
        self.load = 12.0
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: load 12.0 is above 10.0 (host config line 2, capped by load limit)', err)
        self.load = 10.0
        self.assertEqual(self.light()[0], 0)

    def test_a_light_wrapper_killed_before_its_record_leaves_the_command_holding_its_slot(self):
        # Code B2 for a light run: the command's group holds the main lock shared and its slot.
        config = self.root / 'host.md'
        config.write_text('## Heavy jobs\n- Light slots: 1\n')
        config.chmod(0o600)
        group = self.killed_at_launch(light=True)
        self.assertTrue(heavy.slot_held(1))
        self.assertIsNotNone(heavy.starting_pid((self.root / 'light-1.lock').read_bytes()))
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: all 1 light slots are in use', err)
        self.classify = lambda argv: True
        code, _, err = self.light()
        self.assertEqual(code, 75)
        self.assertIn('no test ran: light runs still hold their slots', err)
        self.end_group(group)
        self.assertEqual(self.light()[0], 0)
        self.classify = lambda argv: False
        self.assertEqual(self.light()[0], 0)

    def test_mixed_case_discovery_is_heavy_in_the_real_classifier(self):
        # Code B4 = security B2: unittest accepts `discover` in any letter case, so the wrapper admits it as heavy.
        import fcntl
        with mock.patch.object(heavy, 'heavy_command', HEAVY_COMMAND):
            argvs = (['python3', '-m', 'unittest', 'DiScOvEr'], ['/usr/bin/python', '-m', 'unittest', 'Discover', '-s', 'tests'],
                     ['python3', '-m', 'unittest', '-v', 'DISCOVER'])
            for argv in argvs:
                self.assertTrue(heavy.heavy_command(argv), argv)
            config = self.root / 'host.md'
            config.write_text('## Heavy jobs\n- Heavy command: make e2e\n')
            config.chmod(0o600)
            for argv in argvs:
                self.assertTrue(heavy.heavy_command(argv), argv)  # user patterns do not make discovery light
            self.assertFalse(heavy.heavy_command(['python3', '-m', 'unittest', 'tests.discovery']))
            self.take('heavy.lock', fcntl.LOCK_SH)
            with mock.patch.object(heavy.subprocess, 'Popen', side_effect=OSError) as launch:
                code, _, err = self.run_cli('run', '--wait-seconds', '0.1', '--', 'python3', '-m', 'unittest', 'DiScOvEr')
        self.assertEqual(launch.call_count, 0)
        self.assertEqual(code, 75)
        self.assertIn('no test ran: light runs still hold their slots', err)

    def test_classification_reads_the_host_config_once(self):
        # Code B5: the pattern check and the match use one snapshot, so a list replaced in between cannot turn a
        # custom-heavy command light.
        valid = b'## Heavy jobs\n- Heavy command: make e2e\n'
        malformed = b'## Heavy jobs\n- Heavy command: "unclosed\n'
        for reads, argv in (((valid, malformed), ['make', 'e2e']),
                            ((malformed, valid), ['python3', '-m', 'unittest', 'tests.a'])):
            with self.subTest(argv=argv), mock.patch.object(heavy, 'heavy_command', HEAVY_COMMAND), \
                    mock.patch.object(heavy.data_root, 'read_data', side_effect=list(reads)) as read:
                self.assertTrue(heavy.heavy_command(argv))
                self.assertEqual(read.call_count, 1)

    def test_classification_uses_the_gate_patterns_else_the_built_in_list(self):
        with mock.patch.object(heavy, 'heavy_command', HEAVY_COMMAND):
            for argv, expected in ((['python3', '-m', 'unittest', 'tests.a', 'tests.b'], False),
                                   (['python3', '-m', 'unittest'], True),
                                   (['python3', '-m', 'unittest', 'discover'], True),
                                   (['python3', '-m', 'unittest', 'tests.a', 'tests.b', 'tests.c'], True),
                                   (['docker', 'compose', 'up'], True), (['/usr/bin/playwright', 'test'], True),
                                   (['make', 'e2e'], False)):
                self.assertEqual(heavy.heavy_command(argv), expected, argv)
            config = self.root / 'host.md'
            config.write_text('## Heavy jobs\n- Heavy command: make e2e\n')
            config.chmod(0o600)
            self.assertTrue(heavy.heavy_command(['make', 'e2e', '--fast']))
            self.assertFalse(heavy.heavy_command(['docker', 'compose', 'up']))  # patterns replace the built-in list
            # An unreadable user pattern list fails closed: every command is heavy, the user's own pattern included.
            for line in ('- Heavy command: "unclosed', '- Heavy command:', '- Heavy command: pnpm test:e2e\n- Heavy command: \'x'):
                with self.subTest(line=line):
                    config.write_text('## Heavy jobs\n%s\n' % line)
                    for argv in (['docker', 'compose', 'up'], ['pnpm', 'test:e2e'], ['python3', '-m', 'unittest', 'tests.a']):
                        self.assertTrue(heavy.heavy_command(argv), argv)
            # No `Heavy command:` line in the section, or one only outside it, or no host config: the built-in list.
            for text in ('## Heavy jobs\n- Light slots: 2\n', '## Other\n- Heavy command: "unclosed\n## Heavy jobs\n', None):
                with self.subTest(text=text):
                    if text is None:
                        config.unlink()
                    else:
                        config.write_text(text)
                    self.assertFalse(heavy.heavy_command(['python3', '-m', 'unittest', 'tests.a']))
                    self.assertFalse(heavy.heavy_command(['pnpm', 'test:e2e']))
                    self.assertTrue(heavy.heavy_command(['docker', 'compose', 'up']))

    def test_status_shows_light_slots_and_a_waiting_heavy_job(self):
        import fcntl
        text = self.run_cli('status')[1]
        self.assertIn('heavy lock: free\nsecond heavy lock: free\n', text)
        self.assertIn('light slots: 0 of 3 in use (built-in default, logical core count unavailable)\n', text)
        self.assertIn('heavy job waiting: no\n', text)
        self.take('heavy.lock', fcntl.LOCK_SH)
        slot = self.take('light-2.lock', fcntl.LOCK_EX)
        now = int(time.time())
        os.pwrite(slot, (json.dumps({'v': 1, 'pid': os.getpid(), 'child': None, 'started': now, 'deadline': now + 60,
                                     'label': 'beta', 'repo_name': 'demo', 'dispatch': 'd-1', 'exe': 'python3'}) + '\n').encode(), 0)
        self.take('heavy-intent.lock', fcntl.LOCK_SH)  # heavy waiters hold the intent lock shared
        (self.root / 'host.md').write_text('## Heavy jobs\n- Load limit: 6\n')
        with mock.patch.object(heavy, 'process_age', return_value=0), \
                mock.patch.object(heavy.os, 'cpu_count', return_value=8):
            text = self.run_cli('status')[1]
        self.assertIn('light slots: 1 of 2 in use (8 logical cores)\nlight slot 2:\n  label: beta\n', text)
        for part in ('repo: demo', 'dispatch: d-1', 'command: python3', 'heavy job waiting: yes',
                     'load limit: 6 (host config line 2)',
                     'light load limit: 6 (host config line 2, capped by load limit)'):
            self.assertIn(part, text)
        self.assertNotIn(str(self.home), text)

    def test_status_does_not_report_a_light_admission_as_a_heavy_waiter(self):
        # Code B11: a light admission holds the intent lock exclusively; only a shared holder is a heavy waiter.
        import fcntl
        holder = self.take('heavy-intent.lock', fcntl.LOCK_EX)
        self.assertIn('heavy job waiting: no\n', self.run_cli('status')[1])
        fcntl.flock(holder, fcntl.LOCK_UN)
        fcntl.flock(holder, fcntl.LOCK_SH | fcntl.LOCK_NB)
        self.assertIn('heavy job waiting: yes\n', self.run_cli('status')[1])

    def test_status_counts_a_free_slot_whose_record_names_a_live_group(self):
        # Code B7: the wrapper died, its kernel lock is gone, but its group still runs; admission skips the slot.
        worker = subprocess.Popen(['sleep', '30'], start_new_session=True)
        self.addCleanup(self.stop, worker)
        now = int(time.time())
        slot = self.root / 'light-3.lock'
        slot.write_text(json.dumps({'v': 1, 'pid': os.getpid(), 'child': worker.pid, 'started': now,
                                    'deadline': now + 60, 'label': 'orphan'}) + '\n')
        slot.chmod(0o600)
        text = self.run_cli('status')[1]
        self.assertIn('light slots: 1 of 3 in use (built-in default, logical core count unavailable)\n', text)
        self.assertIn("light slot 3: held by a stopped wrapper's live group\n", text)
        self.assertNotIn('orphan', text)
        self.stop(worker)
        self.assertIn('light slots: 0 of 3 in use (built-in default, logical core count unavailable)\n',
                      self.run_cli('status')[1])



def vm_text(free, inactive, speculative, file_backed=None, purgeable=None):
    lines = ['Mach Virtual Memory Statistics: (page size of 16384 bytes)', 'Pages free: %d.' % free,
             'Pages active: 170000.', 'Pages inactive: %d.' % inactive, 'Pages speculative: %d.' % speculative]
    if purgeable is not None:
        lines.append('Pages purgeable: %d.' % purgeable)
    if file_backed is not None:
        lines.append('File-backed pages: %d.' % file_backed)
    return '\n'.join(lines) + '\n'


def fake_run(stdout, returncode=0, error=None):
    def run(argv, **_kwargs):
        if error:
            raise error
        return subprocess.CompletedProcess(argv, returncode, stdout, '')
    return run


def pressure_text(percent):
    return ('The system has 17179869184 (1048576 pages with a page size of 16384).\n'
            'System-wide memory free percentage: %s%%\n' % percent)


def routed_run(vm, pressure=None, memsize='17179869184\n', error=None):
    """Fake `run` answering each program by basename; `pressure` None makes memory_pressure fail."""
    def run(argv, **_kwargs):
        name = os.path.basename(argv[0])
        if name == 'memory_pressure':
            if pressure is None:
                raise error or OSError('no memory_pressure')
            return subprocess.CompletedProcess(argv, 0, pressure, '')
        if name == 'sysctl':
            return subprocess.CompletedProcess(argv, 0, memsize, '')
        return subprocess.CompletedProcess(argv, 0, vm, '')
    return run


class TimerTest(HeavyRunBase):
    """The maximum run time counts from the command's start; the wait before it has its own cap. Fake clock, no sleeps."""

    def setUp(self):
        super().setUp()
        self.now = 0.0
        self.load = 30.0  # above the default Load limit 25, so the wrapper waits
        self.ready_at = None  # fake time when the load drops
        self.started = self.killed = None
        self.run_for = None

        def sleep(seconds):
            self.now += seconds
            if self.ready_at is not None and self.now >= self.ready_at:
                self.load = 1.0

        clock = types.SimpleNamespace(monotonic=lambda: self.now, monotonic_ns=lambda: int(self.now * 10 ** 9),
                                      sleep=sleep, time=time.time, time_ns=time.time_ns)
        for target, name, value in ((heavy, 'time', clock), (heavy, 'group_alive', lambda group: False),
                                    (heavy.signal, 'signal', lambda *a: None), (heavy.os, 'killpg', self.kill)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        child = mock.Mock(pid=4242)
        child.poll.side_effect = lambda: 0 if self.killed is not None or self.now >= self.started + self.run_for else None
        start = mock.patch.object(heavy.subprocess, 'Popen', side_effect=self.popen(child))
        self.start = start.start()
        self.addCleanup(start.stop)

    def popen(self, child):
        def start(*_args, **_kwargs):
            self.started = self.now
            return child
        return start

    def kill(self, group, number):
        if self.killed is None:
            self.killed = self.now

    def timed(self, wait, max_seconds):
        return self.run_cli('run', '--wait-seconds', wait, '--max-seconds', max_seconds, '--', 'make', 'build', poll='5')

    def test_the_wait_does_not_count_toward_the_maximum_run_time(self):
        self.ready_at, self.run_for = 50.0, 50.0
        code, _, err = self.timed('100', '60')  # 50 s waiting plus 50 s running is past 60 s in all
        self.assertEqual(code, 0, err)
        self.assertEqual(self.started, 50.0)
        self.assertIsNone(self.killed)

    def test_the_maximum_run_time_counts_from_the_start_after_admission(self):
        self.ready_at, self.run_for = 50.0, 1000.0
        code, _, err = self.timed('100', '60')
        self.assertEqual(code, 124)
        self.assertIn('stopped after the maximum run time', err)
        self.assertAlmostEqual(self.killed - self.started, 60.0, delta=0.2)

    def test_launch_and_record_time_do_not_extend_the_run_or_move_the_recorded_deadline(self):
        # Code B8: the clock advances 30 s inside Popen and 20 s while the record is written.
        self.ready_at, self.run_for = 50.0, 1000.0
        self.wall = 1000000
        published = []
        child = mock.Mock(pid=4242)
        child.poll.side_effect = lambda: 0 if self.killed is not None else None

        def popen(*_args, **_kwargs):
            self.started = self.now
            self.now += 30
            return child

        def record(fd, data):
            self.now += 20
            published.append(data)

        clock = types.SimpleNamespace(monotonic=lambda: self.now, monotonic_ns=lambda: int(self.now * 10 ** 9),
                                      sleep=heavy.time.sleep, time=lambda: self.wall + self.now, time_ns=time.time_ns)
        with mock.patch.object(heavy.subprocess, 'Popen', side_effect=popen), mock.patch.object(heavy, 'time', clock), \
                mock.patch.object(heavy, 'record', record):
            code, _, err = self.timed('100', '60')
        self.assertEqual(code, 124, err)
        admitted = self.started  # the start instant is taken right before the launch
        self.assertEqual(published[0]['started'], self.wall + int(admitted))
        self.assertEqual(published[0]['deadline'], self.wall + int(admitted) + 60)
        self.assertAlmostEqual(self.killed, admitted + 60, delta=0.2)

    def test_the_wait_has_its_own_cap(self):
        code, _, err = self.timed('30', '600')  # load never drops
        self.assertEqual(code, 75)
        self.assertIn('no test ran: load 30.0 is above 25.0', err)
        self.start.assert_not_called()
        self.assertGreaterEqual(self.now, 30.0)
        self.assertLess(self.now, 40.0)


class VersionBatchTest(HeavyRunBase):
    def test_full_suite_note_is_advisory_and_only_off_the_open_release_branch(self):
        from tests.merge_check_fixture import VersionRepository
        import project_store

        repo = VersionRepository(self)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(repo.root)
        repo.settings()
        test = 'import unittest\nclass T(unittest.TestCase):\n    def test_pass(self):\n        pass\n'
        repo.commit({'tests/__init__.py': '', 'tests/test_sample.py': test, 'tests/test_other.py': test})
        repo.git('update-ref', 'refs/remotes/origin/main', repo.base)
        repo.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        repo.git('branch', 'unit')
        full = ('tests.test_sample', 'tests.test_other')
        note = 'the full suite belongs to the version test stage'
        for branch, setting, modules, count in (('unit', 'on', full, 1), ('unit', 'on', full[:1], 0),
                                                 (repo.branch, 'on', full, 0), ('unit', 'off', full, 0)):
            with self.subTest(branch=branch, setting=setting, modules=modules):
                repo.git('switch', '-q', branch)
                project_store.write_setting(repo.root, 'release-branch', setting)
                code, out, err = self.run_cli('run', '--batch', '--', 'python3', '-m', 'unittest', *modules)
                self.assertEqual(code, 0, err + out)
                self.assertIn(f'=== batch: {len(modules)} modules', out)
                self.assertEqual((out + err).count(note), count)


class BatchTest(HeavyRunBase):
    """`run --batch`: one admission and one lock, each module its own child; synthetic modules and fake readings."""

    MODULES = {
        'batch_ok': 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n',
        'batch_fail': ('import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n'
                       '        for n in range(500):\n            print("line %d" % n)\n        self.fail("no")\n'
                       '    def test_b(self):\n        raise RuntimeError("boom")\n'),
        'batch_slow': 'import time, unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        time.sleep(30)\n',
        # Stdout that ends with a summary-shaped block after the real one on stderr.
        'batch_noisy': ('import atexit, sys, unittest\n'
                        'atexit.register(lambda: print("Ran 99 tests in 0.0s\\n\\nFAILED (failures=7)"))\n'
                        'class T(unittest.TestCase):\n    def test_a(self):\n        self.fail("real")\n'),
        'batch_malformed': ('import atexit, sys, unittest\n'
                            'atexit.register(lambda: print("Ran 1 test in 0.0s\\n\\nFAILED (failures=)"))\n'
                            'class T(unittest.TestCase):\n    def test_a(self):\n        self.fail("real")\n'),
        'batch_loud': ('import sys, unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n'
                       '        for n in range(3000):\n            sys.stderr.write("loud %04d %s\\n" % (n, "x" * 70))\n'
                       '        self.fail("loud")\n'),
        'batch_skip': ('import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n'
                       '    @unittest.skip("synthetic")\n    def test_b(self):\n        pass\n'),
        'batch_empty': 'import unittest\n',
        'batch_quiet': 'import os\nos._exit(0)\n',  # exits 0 before unittest prints a summary
    }

    def setUp(self):
        super().setUp()
        folder = Path(tempfile.mkdtemp(dir=self.home))
        for name, text in self.MODULES.items():
            (folder / (name + '.py')).write_text(text)
        here = os.getcwd()
        os.chdir(folder)
        self.addCleanup(os.chdir, here)

    def batch(self, *modules, options=()):
        return self.run_cli('run', '--label', 'batch', '--batch', *options, '--',
                            sys.executable, '-m', 'unittest', *modules)

    def test_runs_each_module_under_one_admission(self):
        watches = []
        real = heavy.MemoryWatch

        def watch(**kwargs):
            watches.append(kwargs)
            return real(**kwargs)
        with mock.patch.object(heavy, 'MemoryWatch', watch):
            code, out, _ = self.batch('batch_ok', 'batch_fail', 'batch_ok')
        self.assertEqual(code, 1)
        self.assertEqual(len(watches), 1)
        lines = [line for line in out.splitlines() if line.startswith('=== ')]
        self.assertRegex(lines[0], r'^=== batch_ok rc=0 [0-9.]+s OK$')
        self.assertRegex(lines[1], r'^=== batch_fail rc=1 [0-9.]+s FAILED \(failures=1, errors=1\)$')
        self.assertRegex(lines[2], r'^=== batch_ok rc=0 [0-9.]+s OK$')
        self.assertRegex(lines[3], r'^=== batch: 3 modules, 2 OK, 1 FAILED, 0 TIMEOUT, 0 NOT RUN; tests ran 4, '
                                   r'failures 1, errors 1; [0-9.]+s$')
        self.assertEqual(heavy.lock_state(), 'free')

    def test_prints_the_failure_summary_never_the_raw_output(self):
        _, out, err = self.batch('batch_ok', 'batch_fail')
        self.assertEqual(out.split('=== batch_fail ')[0].count('\n'), 1)  # nothing after the passing module's line
        body = out.split('=== batch:')[1]
        self.assertNotIn('line 1', out)
        self.assertNotIn('Traceback', out)
        self.assertIn('new failures: 2 in 2 clusters; baseline failures: 0', body)
        self.assertIn('batch_fail.T.test_a AssertionError batch_fail.py:6 no', body)
        self.assertIn('batch_fail.T.test_b RuntimeError batch_fail.py:8 boom', body)
        self.assertIn('  rerun: batch_fail', body)
        self.assertIn('output not kept', err)  # no repository here, so nothing to keep it under

    def test_a_module_past_its_own_cap_is_stopped_and_the_next_runs(self):
        start = time.monotonic()
        code, out, _ = self.batch('batch_slow', 'batch_ok', options=('--max-seconds-each', '0.5'))
        self.assertLess(time.monotonic() - start, 25)
        self.assertEqual(code, 1)
        self.assertRegex(out, r'(?m)^=== batch_slow rc=124 [0-9.]+s TIMEOUT$')
        self.assertRegex(out, r'(?m)^=== batch_ok rc=0 [0-9.]+s OK$')
        self.assertRegex(out, r'(?m)^=== batch: 2 modules, 1 OK, 0 FAILED, 1 TIMEOUT, 0 NOT RUN')

    def test_a_light_module_stopped_by_the_default_names_the_option(self):
        self.classify = lambda argv: False
        with mock.patch.object(heavy, 'LIGHT_MINUTES', 0.02):
            for options, named in (((), 1), (('--max-seconds-each', '0.5'), 0), (('--max-seconds', '0.5'), 0)):
                with self.subTest(options=options):
                    _, out, err = self.batch('batch_slow', options=options)
                    self.assertRegex(out, r'(?m)^=== batch_slow rc=124 [0-9.]+s TIMEOUT$')
                    self.assertEqual(err.count('a light run that gives no time; --max-minutes-each sets'), named)

    def test_the_limit_that_was_set_names_the_stop_however_long_the_cleanup_takes(self):
        self.classify = lambda argv: False
        real = heavy.supervise

        def slow_cleanup(*args):
            result = real(*args)
            time.sleep(1.5)  # past the module limit, as a slow termination and pipe cleanup can be
            return result
        with mock.patch.object(heavy, 'LIGHT_MINUTES', 0.02), mock.patch.object(heavy, 'supervise', slow_cleanup):
            for options, named in ((('--max-seconds', '0.6'), 0), ((), 1)):
                with self.subTest(options=options):
                    _, out, err = self.batch('batch_slow', options=options)
                    self.assertRegex(out, r'(?m)^=== batch_slow rc=124 [0-9.]+s TIMEOUT$')
                    self.assertEqual(err.count('a light run that gives no time; --max-minutes-each sets'), named)
                    self.assertEqual(out.count('; stopped: the batch reached its maximum run time'), 1 - named)

    def test_all_passing_exits_zero(self):
        code, out, _ = self.batch('batch_ok', 'batch_ok')
        self.assertEqual(code, 0)
        self.assertEqual(len([line for line in out.splitlines() if line.startswith('===')]), 3)

    def test_a_failed_recheck_waits_with_the_lock_held_then_continues(self):
        answers = [('load 40.0 is above 25.0', 'load'), ('load 40.0 is above 25.0', 'load'), (None, None)]
        held = []

        def recheck(config, deadline=None, *, unit_test=False, watch=None):
            held.append(heavy.lock_state())
            return answers.pop(0) if answers else (None, None)
        with mock.patch.object(heavy, 'batch_recheck', recheck):
            code, out, err = self.batch('batch_ok', 'batch_ok')
        self.assertEqual(code, 0)
        self.assertEqual(set(held), {'held'})
        self.assertGreaterEqual(len(held), 3)
        self.assertIn('batch waiting on load', err)

    def test_the_wait_cap_between_modules_ends_the_batch_and_frees_the_lock(self):
        with mock.patch.object(heavy, 'batch_recheck', lambda *_args, **_kwargs: ('memory pressure is critical', 'memory')):
            code, out, _ = self.batch('batch_ok', 'batch_ok', 'batch_ok', options=('--wait-seconds', '0.2'))
        self.assertEqual(code, 1)
        self.assertRegex(out, r'(?m)^=== batch_ok NOT RUN$')
        self.assertRegex(out, r'(?m)^=== batch: 3 modules, 1 OK, 0 FAILED, 0 TIMEOUT, 2 NOT RUN; .*; stopped: the wait '
                              r'cap ended before the next module: memory pressure is critical$')
        self.assertEqual(heavy.lock_state(), 'free')

    def test_batch_of_three_uses_the_unit_test_memory_fallback_between_modules(self):
        self.classify = lambda argv: False
        self.pressure = None
        code, out, _ = self.batch('batch_ok', 'batch_skip', 'batch_ok', options=('--jobs', '1', '--wait-seconds', '1'))
        self.assertEqual(code, 0, out)
        self.assertIn('=== batch: 3 modules, 3 OK, 0 FAILED, 0 TIMEOUT, 0 NOT RUN', out)

    def test_recheck_reads_load_and_pressure_only(self):
        config = dict(heavy.DEFAULTS, load=10, memory_gb=4)
        self.assertEqual(heavy.batch_recheck(config), (None, None))
        self.load = 11
        self.assertEqual(heavy.batch_recheck(config)[1], 'load')
        self.load, self.pressure = 1, 'critical'
        self.assertEqual(heavy.batch_recheck(config)[1], 'memory')
        self.pressure, self.free = 'warning', 8
        self.assertEqual(heavy.batch_recheck(config), (None, None))
        self.free = 2
        self.assertEqual(heavy.batch_recheck(config)[1], 'memory')
        self.pressure = None
        self.assertEqual(heavy.batch_recheck(config), ('memory pressure is unreadable', 'memory'))
        with mock.patch.object(heavy, 'read_swapout_bytes', side_effect=AssertionError('no swap-out window')):
            self.pressure = 'normal'
            heavy.batch_recheck(config)

    def test_the_unit_test_recheck_fallback_keeps_the_other_gates(self):
        config = dict(heavy.DEFAULTS, load=10, memory_gb=0.5)
        for load, pressure, free, reason in (
            (11, None, 8, ('load 11.0 is above 10.0', 'load')),
            (1, 'critical', 8, ('memory pressure is critical', 'memory')),
            (1, 'warning', 0.25, ('memory pressure is warning', 'memory')),
            (1, None, 0.25, ('memory pressure is unreadable', 'memory')),
            (1, None, None, ('memory pressure is unreadable', 'memory')),
            (1, None, 0.5, (None, None)),
        ):
            with self.subTest(load=load, pressure=pressure, free=free):
                self.load, self.pressure, self.free = load, pressure, free
                self.assertEqual(heavy.batch_recheck(config, unit_test=True), reason)

    def test_a_pause_between_modules_stops_the_batch(self):
        calls = []
        with mock.patch.object(heavy, 'pause_active', lambda: calls.append(1) or len(calls) > 2):
            code, out, _ = self.batch('batch_ok', 'batch_ok')
        self.assertEqual(code, 1)
        self.assertIn('stopped: a pause is active', out)

    def test_a_pause_during_an_unhealthy_wait_releases_admission_before_the_cap(self):
        # Final round B2: the pause is checked during the inter-module wait, not only after a healthy recheck.
        calls, held = [], []

        def recheck(config, deadline=None, *, unit_test=False, watch=None):
            held.append(heavy.lock_state())
            return 'load 40.0 is above 25.0', 'load'

        def paused():
            calls.append(1)
            return len(calls) > 3  # entry, the second check and the wait's first check pass; then the pause begins
        start = time.monotonic()
        with mock.patch.object(heavy, 'batch_recheck', recheck), mock.patch.object(heavy, 'pause_active', paused):
            code, out, _ = self.batch('batch_ok', 'batch_ok', options=('--wait-seconds', '600'))
        self.assertLess(time.monotonic() - start, 60)
        self.assertEqual(code, 1)
        self.assertEqual(held, ['held'])
        self.assertRegex(out, r'(?m)^=== batch_ok NOT RUN$')
        self.assertIn('stopped: a pause is active', out)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_refuses_a_command_that_is_not_a_module_list(self):
        for command in (['sleep', '1'], [sys.executable, '-m', 'unittest'],
                        [sys.executable, '-m', 'unittest', 'discover'], [sys.executable, '-m', 'unittest', '-v', 'a'],
                        [sys.executable, '-m', 'pytest', 'a']):
            with self.subTest(command=command):
                code, out, err = self.run_cli('run', '--batch', '--', *command)
                self.assertEqual(code, 2)
                self.assertIn('--batch needs', err)
                self.assertEqual(out, '')

    def test_per_module_options_need_batch(self):
        code, _, err = self.run_cli('run', '--max-minutes-each', '5', '--', 'true')
        self.assertEqual(code, 2)
        self.assertIn('--max-minutes-each needs --batch', err)

    def test_light_modules_take_one_light_slot_when_no_heavy_job_waits(self):
        seen = []
        self.classify = lambda argv: seen.append(list(argv)) or False
        slots = []
        real = heavy.take_slot

        def take(*args):
            slots.append(1)
            return real(*args)
        with mock.patch.object(heavy, 'take_slot', take), mock.patch.object(heavy, 'slots_usable', lambda count: True):
            code, out, _ = self.batch('batch_ok', 'batch_ok', 'batch_ok', options=('--jobs', '1'))
        self.assertEqual(code, 0)
        self.assertEqual(len(slots), 1)
        # Classified as each module would be on its own: `<python> -m unittest <module>`.
        # The argv it launches is classified too, so a host rule for this interpreter applies (security round 2 B1).
        self.assertEqual(seen, [['python3', '-m', 'unittest', 'batch_ok']] * 3 + [
            [sys.executable, '-m', 'unittest', 'batch_ok']] * 3)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_refuses_a_look_alike_interpreter_and_runs_nothing(self):
        marker = Path(os.getcwd()) / 'ran'
        fakes = Path(tempfile.mkdtemp(dir=self.home))
        (fakes / 'sub').mkdir()
        for path in (fakes / 'python3-tool', fakes / 'sub' / 'python'):
            path.write_text('#!/bin/sh\ntouch %s\n' % marker)
            path.chmod(0o700)
            with self.subTest(path=path.name):
                code, _, err = self.run_cli('run', '--batch', '--', str(path), '-m', 'unittest', 'batch_ok')
                self.assertEqual(code, 2)
                self.assertIn('--batch needs', err)
        self.assertFalse(marker.exists())
        code, out, _ = self.run_cli('run', '--batch', '--', 'python3', '-m', 'unittest', 'batch_ok')
        self.assertEqual(code, 0)
        self.assertRegex(out, r'(?m)^=== batch_ok rc=0 ')

    def test_launches_the_wrappers_own_interpreter(self):
        launched = []
        real = subprocess.Popen

        def popen(argv, **kwargs):
            launched.append(list(argv))
            return real(argv, **kwargs)
        with mock.patch.object(heavy.subprocess, 'Popen', popen):
            self.run_cli('run', '--batch', '--', 'python3', '-m', 'unittest', 'batch_ok')
        self.assertEqual(launched, [[sys.executable, '-m', 'unittest', 'batch_ok']])

    def test_a_wait_that_ends_with_the_batch_names_the_batch_end(self):
        # The batch can end between the two clock reads at the top of the loop.
        stops = iter([None, 'the batch reached its maximum run time'])
        with mock.patch.object(heavy, 'batch_recheck', side_effect=AssertionError('no reading past the end')):
            why = heavy.batch_wait({}, 30, 0.01, lambda: next(stops), time.monotonic() - 1, mock.Mock())
        self.assertEqual(why, 'the batch reached its maximum run time')

    def test_a_recheck_that_recovers_after_the_batch_end_starts_nothing(self):
        healthy_at = []

        def recheck(config, deadline=None, *, unit_test=False, watch=None):
            if not healthy_at:
                healthy_at.append(time.monotonic() + 1.5)
            return (None, None) if time.monotonic() >= healthy_at[0] else ('load 40.0 is above 25.0', 'load')
        with mock.patch.object(heavy, 'batch_recheck', recheck):
            code, out, _ = self.batch('batch_ok', 'batch_ok', options=('--max-seconds', '1', '--wait-seconds', '30'))
        self.assertEqual(code, 1)
        self.assertRegex(out, r'(?m)^=== batch_ok NOT RUN$')
        self.assertIn('stopped: the batch reached its maximum run time', out)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_a_signal_during_a_successful_recheck_starts_nothing_and_restores_handlers(self):
        before = signal.getsignal(signal.SIGTERM)

        def recheck(config, deadline=None, *, unit_test=False, watch=None):
            os.kill(os.getpid(), signal.SIGTERM)  # handled by the batch's own handler in this thread
            return None, None
        with mock.patch.object(heavy, 'batch_recheck', recheck):
            code, out, _ = self.batch('batch_ok', 'batch_ok')
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertRegex(out, r'(?m)^=== batch_ok NOT RUN$')
        self.assertIn('stopped: a signal stopped the batch', out)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_a_holder_record_failure_after_launch_stops_and_reaps_the_group(self):
        children = []

        def fail(fd, data):
            children.append(data['child'])
            raise OSError('record write failed')
        start = time.monotonic()
        with mock.patch.object(heavy, 'record', fail):
            code, out, _ = self.batch('batch_slow', 'batch_ok')
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual(code, 1)
        self.assertRegex(out, r'(?m)^=== batch_slow rc=1 [0-9.]+s STOPPED \(setup failed\)$')
        self.assertRegex(out, r'(?m)^=== batch_ok NOT RUN$')
        self.assertFalse(heavy.group_alive(children[0]))
        self.assertEqual(heavy.lock_state(), 'free')

    def test_a_reader_start_failure_after_launch_stops_and_reaps_the_group(self):
        children = []
        real = heavy.record

        def keep(fd, data):
            children.append(data['child'])
            return real(fd, data)
        with mock.patch.object(heavy, 'record', keep), \
                mock.patch.object(heavy, 'start_readers', side_effect=RuntimeError('no thread')):
            code, out, _ = self.batch('batch_slow')
        self.assertEqual(code, 1)
        self.assertIn('STOPPED (setup failed)', out)
        self.assertFalse(heavy.group_alive(children[0]))
        self.assertEqual(heavy.lock_state(), 'free')

    def test_counts_and_receipts_come_from_stderr_not_noisy_stdout(self):
        tails = []
        with mock.patch.object(heavy, 'receipt_dispatch', lambda command: 'd1'), \
                mock.patch.object(heavy, 'worktree_state', lambda: ('h', True)), \
                mock.patch.object(heavy, 'write_receipt', lambda *a, **k: tails.append(bytes(a[4]))):
            code, out, _ = self.batch('batch_noisy', 'batch_malformed', 'batch_ok')
        self.assertEqual(code, 1)
        self.assertRegex(out, r'(?m)^=== batch_noisy rc=1 [0-9.]+s FAILED \(failures=1, errors=0\)$')
        self.assertRegex(out, r'(?m)^=== batch_malformed rc=1 [0-9.]+s FAILED \(failures=1, errors=0\)$')
        self.assertRegex(out, r'(?m)^=== batch_ok rc=0 ')
        self.assertRegex(out, r'(?m)^=== batch: 3 modules, 1 OK, 2 FAILED, 0 TIMEOUT, 0 NOT RUN; tests ran 3, ')
        self.assertEqual(len(tails), 2)  # only the modules that did not pass
        self.assertTrue(all(b'Ran 99' not in tail and b'failures=)' not in tail for tail in tails))
        self.assertIn(b'Ran 1 test', tails[0])

    def test_a_malformed_summary_counts_as_unavailable(self):
        self.assertIsNone(heavy.summary_counts(b'Ran 1 test in 0.1s\n\nFAILED (failures=)\n'))
        self.assertIsNone(heavy.summary_counts(b'no summary'))
        self.assertEqual(heavy.summary_counts(b'Ran 3 tests in 0.1s\n\nFAILED (failures=1, errors=1)\n'), (3, 1, 1))

    def test_a_stalled_output_sink_does_not_hold_the_lock_or_block_cancellation(self):
        release = threading.Event()
        self.addCleanup(release.set)

        class Stalled(io.StringIO):
            def write(self, text):
                release.wait(10)
                return super().write(text)

        def recheck(config, deadline=None, *, unit_test=False, watch=None):
            os.kill(os.getpid(), signal.SIGTERM)
            return None, None
        start = time.monotonic()
        with mock.patch.object(heavy, 'BATCH_OUTPUT_GRACE', 0.2), mock.patch.object(heavy, 'batch_recheck', recheck), \
                contextlib.redirect_stdout(Stalled()), contextlib.redirect_stderr(io.StringIO()):
            code = heavy.main(['--poll', '0.02', 'run', '--label', 'batch', '--batch', '--', sys.executable, '-m',
                               'unittest', 'batch_fail', 'batch_ok'])
        self.assertLess(time.monotonic() - start, 8)
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_the_holder_record_names_each_module_child(self):
        children = []
        real = heavy.record

        def keep(fd, data):
            children.append(data['child'])
            return real(fd, data)
        with mock.patch.object(heavy, 'record', keep):
            self.batch('batch_ok', 'batch_ok')
        self.assertEqual(len(children), 2)
        self.assertNotEqual(children[0], children[1])

    def test_a_healthy_recheck_after_the_inter_module_wait_cap_starts_nothing(self):
        # Code round 2 B1: the inter-module wait cap holds even when the reading that comes back healthy started at or
        # after it, or crossed it while being taken.
        class Out:
            def put(self, text, err=False):
                pass
        for poll, answers in ((5, [('load 40.0 is above 25.0', 'load'), (None, None)]),
                              (2, [('load 40.0 is above 25.0', 'load'), (None, None)]),
                              (5, [(None, None)])):
            with self.subTest(poll=poll, readings=len(answers)):
                clock, pending = [0.0], list(answers)

                def recheck(config, deadline=None, *, unit_test=False, watch=None):
                    clock[0] += 6  # each reading takes 6 s of fake time
                    return pending.pop(0)
                fake = types.SimpleNamespace(monotonic=lambda: clock[0],
                                             sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))
                with mock.patch.object(heavy, 'time', fake), mock.patch.object(heavy, 'batch_recheck', recheck):
                    why = heavy.batch_wait(dict(heavy.DEFAULTS), 5 if len(answers) == 1 else 10, poll,
                                           lambda: None, None, Out())
                self.assertTrue(why and why.startswith('the wait cap ended before the next module'), why)

    def test_a_failed_holder_record_with_a_surviving_group_keeps_the_lock_until_the_group_ends(self):
        # Code round 2 B2: when the holder record cannot be published and the group survives the stop, the wrapper
        # tries the record once more and then keeps the lock until the group is gone, so no job starts beside it.
        writes, seen = [], []

        def fail(fd, data):
            writes.append(data['child'])
            raise OSError('record write failed')

        def survive(child):
            signal_group = heavy.signal_group
            signal_group(child.pid, signal.SIGKILL)
            child.wait()
            return False
        alive = [3]

        def group_alive(group):
            if alive[0]:
                alive[0] -= 1
                seen.append(heavy.lock_state())
                return True
            return False
        with mock.patch.object(heavy, 'record', fail), mock.patch.object(heavy, 'stop_group', survive), \
                mock.patch.object(heavy, 'group_alive', group_alive):
            code, out, _ = self.batch('batch_slow', 'batch_ok')
        self.assertEqual(code, 1)
        self.assertEqual(len(writes), 2)
        self.assertEqual(seen, ['held'] * 3)
        self.assertIn('its group is still running', out)
        self.assertEqual(heavy.lock_state(), 'free')

    def receipts(self, *modules):
        states = []
        with mock.patch.object(heavy, 'receipt_dispatch', lambda command: 'd1'), \
                mock.patch.object(heavy, 'worktree_state', lambda: ('h', True)), \
                mock.patch.object(heavy, 'write_receipt',
                                  lambda *a, **k: states.append((a[1][0], a[3], heavy.lock_state()))):
            code, _, _ = self.batch(*modules)
        return code, states

    def test_a_batch_records_receipts_only_for_modules_that_did_not_pass(self):
        # Code round 3 B1 and B2: a pass in a batch is never reused, so neither a different Python on the verifier's
        # PATH nor a newer failure published before the deferred flush can be outweighed by it; a failure still
        # hides an earlier pass.
        code, states = self.receipts('batch_ok', 'batch_fail', 'batch_ok')
        self.assertEqual(code, 1)
        self.assertEqual([(module, status != 0) for module, status, _ in states], [('batch_fail', True)])

    def test_a_zero_exit_without_a_full_pass_records_a_receipt(self):
        # Final round B1: a zero exit with a skip, no test or no readable summary is negative evidence that hides an
        # earlier pass of the module; only a coherent full pass records nothing.
        code, states = self.receipts('batch_ok', 'batch_skip', 'batch_empty', 'batch_quiet')
        self.assertEqual(code, 1)
        self.assertEqual([module for module, _, _ in states], ['batch_skip', 'batch_empty', 'batch_quiet'])
        self.assertEqual([status for module, status, _ in states if module != 'batch_empty'], [0, 0])

    def test_batch_receipts_are_published_after_the_lock_is_released(self):
        # Security round 2 B3: a stalled receipt writer never holds the machine lock.
        code, states = self.receipts('batch_fail', 'batch_fail')
        self.assertEqual(code, 1)
        self.assertEqual([state for _, _, state in states], ['free', 'free'])

    def test_a_warning_after_the_cap_starts_no_free_memory_probe(self):
        # Code round 3 B3: the recheck checks the cap before each probe, so a warning that comes back after it starts
        # no free-memory reading.
        clock = [0.0]

        def pressure():
            clock[0] = 20.0  # the pressure probe returns after the cap
            return 'warning'
        fake = types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda seconds: None)
        with mock.patch.object(heavy, 'time', fake), mock.patch.object(heavy, 'read_pressure', pressure), \
                mock.patch.object(heavy, 'read_free_gb', side_effect=AssertionError('probe after the cap')):
            reason, kind = heavy.batch_recheck(dict(heavy.DEFAULTS), 10.0)
        self.assertEqual(kind, 'memory')
        self.assertIn('wait cap', reason)

    def test_recheck_probe_timeouts_end_at_the_cap(self):
        # Code round 3 B3: each probe's own timeout is cut to the time left before the cap.
        seen = []

        def run(argv, **kwargs):
            seen.append(kwargs['timeout'])
            return subprocess.CompletedProcess(argv, 0, '1\n', '')
        with mock.patch.object(heavy, 'read_pressure', READ_PRESSURE), mock.patch.object(heavy.subprocess, 'run', run):
            self.assertEqual(heavy.batch_recheck(dict(heavy.DEFAULTS), time.monotonic() + 1.0), (None, None))
            READ_PRESSURE()
        self.assertEqual(len(seen), 2)
        self.assertLessEqual(seen[0], 1.0)
        self.assertEqual(seen[1], 5)

    def test_a_cap_crossed_while_the_environment_is_prepared_starts_no_probe(self):
        # The remaining time is read just before each launch, with no floor above it: a spent budget skips the probe.
        clock = [0.0]

        def prepare():
            clock[0] = 20.0  # preparing the environment takes the recheck past its cap
            return {}
        fake = types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda seconds: None)
        with mock.patch.object(heavy, 'time', fake), mock.patch.object(heavy.run_env, 'environment', prepare), \
                mock.patch.object(heavy.subprocess, 'run', side_effect=AssertionError('probe after the cap')):
            heavy.PROBE_DEADLINE = 10.0
            try:
                self.assertIsNone(READ_PRESSURE())
            finally:
                heavy.PROBE_DEADLINE = None

    def test_a_host_rule_for_the_wrappers_own_interpreter_makes_the_batch_heavy(self):
        # Security round 2 B1: admission classifies the argv the batch launches as well as the canonical form.
        self.classify = lambda argv: argv[0] == sys.executable
        slots = []
        with mock.patch.object(heavy, 'take_slot', lambda *a: slots.append(1) or (None, None, None)), \
                mock.patch.object(heavy, 'slots_usable', lambda count: True):
            code, _, _ = self.batch('batch_ok')
        self.assertEqual(code, 0)
        self.assertEqual(slots, [])

    def test_the_output_queue_is_bounded_and_reports_dropped_diagnostics(self):
        # Code round 2 B4, security round 2 B4: queued diagnostics behind a stalled sink stay within a batch-wide
        # budget; status lines still pass and the drop is reported.
        release = threading.Event()
        self.addCleanup(release.set)
        sink = []

        class Stalled(io.StringIO):
            def write(self, text):
                release.wait(10)
                sink.append(text)
                return len(text)
        with mock.patch.object(heavy, 'BATCH_QUEUE_BYTES', 4096), contextlib.redirect_stdout(Stalled()):
            out = heavy.BatchOutput()
            for n in range(50):
                out.put('=== m%d rc=1 0.1s FAILED' % n)
                out.put('d' * 1000, diagnostic=True)
            self.assertLessEqual(out.queued, 4096 + 50 * 64)
            release.set()
            out.close(5)
        text = ''.join(sink)
        self.assertEqual(text.count('=== m'), 50)
        self.assertRegex(text, r'heavy_run: \d+ failure tails dropped')

    def test_the_output_queue_counts_encoded_bytes(self):
        # The diagnostic cap counts the bytes the writer sends, not code points.
        release = threading.Event()
        self.addCleanup(release.set)

        class Stalled(io.StringIO):
            def write(self, text):
                release.wait(10)
                return len(text)
        with mock.patch.object(heavy, 'BATCH_QUEUE_BYTES', 4096), contextlib.redirect_stdout(Stalled()):
            out = heavy.BatchOutput()
            for _ in range(4):
                out.put('é' * 1000, diagnostic=True)  # 2,000 bytes each
            self.assertLessEqual(out.queued, 4096)
            self.assertGreaterEqual(out.dropped, 1)
            release.set()
            out.close(5)

    def test_a_stalled_pipe_does_not_abort_the_wrapper_at_exit(self):
        # Code round 2 B4: with stdout a real pipe nobody reads, the wrapper exits with the batch's own status.
        pre = ('import sys, pwd, types; sys.path.insert(0, %r); '
               'pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_dir=%r); import heavy_run as h; '
               'h.read_load = lambda: 1.0; h.read_free_gb = lambda: 8.0; h.read_pressure = lambda: "normal"; '
               'h.read_swapout_bytes = lambda: 0; h.DEFAULTS["memory_window_seconds"] = 0.01; '
               'h.heavy_command = lambda argv: True; h.BATCH_OUTPUT_GRACE = 0.5; '
               % (str(SCRIPTS), str(self.home)))
        argv = ['--poll', '0.02', 'run', '--label', 'loud', '--batch', '--', sys.executable, '-m', 'unittest'] + [
            'batch_loud'] * 6
        child = subprocess.Popen([sys.executable, '-c', pre + 'sys.exit(h.main(%r))' % (argv,)],
                                 env={'PATH': os.environ['PATH']}, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL)
        self.addCleanup(child.stdout.close)
        self.addCleanup(self.stop, child)
        self.assertEqual(child.wait(timeout=120), 1)
        self.assertEqual(heavy.lock_state(), 'free')

    def test_baseline_needs_batch(self):
        code, _, err = self.run_cli('run', '--baseline', 'main', '--', 'true')
        self.assertEqual(code, 2)
        self.assertIn('--baseline needs --batch', err)


class BatchKeepTest(HeavyRunBase):
    """A batch in a repository keeps its output privately and compares against the cached baseline (review-scope I4)."""

    BASE = ('import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail("old 1")\n'
            '    def test_b(self):\n        pass\n')
    HEAD = ('import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail("old 2")\n'
            '    def test_b(self):\n        print("private line")\n        raise KeyError("new")\n')
    FIXED = ('import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail("old 3")\n'
             '    def test_b(self):\n        pass\n')

    def setUp(self):
        super().setUp()
        self.repo = Path(tempfile.mkdtemp(dir=self.home)).resolve() / 'repo'
        self.repo.mkdir()
        here = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, here)
        self.git('init', '-q', '-b', 'main')
        (self.repo / '.gitignore').write_text('__pycache__/\n')
        self.git('add', '.gitignore')
        self.commit(self.BASE, 'base')
        self.git('switch', '-q', '-c', 'topic')

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], check=True,
                              capture_output=True, text=True, env={'PATH': os.environ['PATH'],
                                                                   'GIT_CONFIG_NOSYSTEM': '1',
                                                                   'GIT_CONFIG_GLOBAL': os.devnull}).stdout.strip()

    def commit(self, text, message):
        (self.repo / 'keep_mod.py').write_text(text)
        self.git('add', 'keep_mod.py')
        self.git('commit', '-q', '-m', message)

    def batch(self, *options):
        return self.run_cli('run', '--label', 'keep', '--batch', *options, '--',
                            sys.executable, '-m', 'unittest', 'keep_mod')

    def kept(self):
        return sorted((self.root / 'state' / 'test-batches').glob('*/*'))

    def newest(self):
        """The newest kept receipt by its completion time (ids of one second do not sort in time order)."""
        receipts = [json.loads((folder / 'batch.json').read_text()) for folder in self.kept()]
        return max(receipts, key=lambda receipt: receipt['time_ns'])

    def test_keeps_the_output_privately_and_names_the_batch(self):
        self.commit(self.HEAD, 'head')
        code, out, _ = self.batch()
        self.assertEqual(code, 1)
        self.assertNotIn('private line', out)
        [folder] = self.kept()
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertIn('=== kept as batch %s; test_summary.py %s prints this again' % (folder.name, folder.name), out)
        self.assertIn('private line', (folder / '0.out').read_text())
        # The stderr evidence the live batch read its failures from is kept beside it, so a replay reads the same
        # (code review of PR 557, round 2).
        evidence = (folder / '0.err').read_text()
        self.assertIn('FAIL: test_a', evidence)
        self.assertNotIn('private line', evidence)
        self.assertEqual(stat.S_IMODE((folder / '0.err').stat().st_mode), 0o600)
        receipt = json.loads((folder / 'batch.json').read_text())
        self.assertEqual(receipt['head'], self.git('rev-parse', 'HEAD'))
        self.assertEqual((receipt['clean_before'], receipt['clean_after'], receipt['baseline']), (True, True, None))
        self.assertEqual(receipt['modules'][0]['failed_ids'], ['keep_mod.T.test_a', 'keep_mod.T.test_b'])
        self.assertNotIn('private line', json.dumps(receipt))
        self.assertNotIn('old 2', json.dumps(receipt))

    def test_reports_only_failures_outside_the_baseline_and_reuses_the_cache(self):
        base = self.git('rev-parse', 'main')
        self.commit(self.HEAD, 'head')
        code, out, _ = self.batch('--baseline', 'main')
        self.assertEqual(code, 1)
        self.assertRegex(out, r'(?m)^=== baseline keep_mod rc=1 [0-9.]+s FAILED \(failures=1, errors=0\)$')
        self.assertIn('=== baseline %s built: 1 known failure' % base[:12], out)
        self.assertIn('new failures: 1 in 1 cluster; baseline failures: 1', out)
        self.assertIn('keep_mod.T.test_b KeyError keep_mod.py:7 \'new\'', out)
        self.assertIn('baseline: keep_mod.T.test_a', out)
        cache = self.root / 'state' / 'test-baselines'
        [entry] = list(cache.glob('*/*'))
        self.assertEqual(entry.name, base + '.json')  # the worktree is gone, only the ids stay
        self.assertEqual(json.loads(entry.read_text())['modules'], {'keep_mod': ['keep_mod.T.test_a']})
        self.assertEqual(len(self.git('worktree', 'list').splitlines()), 1)
        self.commit(self.FIXED, 'fixed')
        code, out, _ = self.batch('--baseline', 'main')
        self.assertEqual(code, 0)
        self.assertNotIn('=== baseline keep_mod', out)
        self.assertIn('=== baseline %s cached: 1 known failure' % base[:12], out)
        self.assertIn('new failures: 0 in 0 clusters; baseline failures: 1', out)
        receipt = self.newest()
        self.assertEqual((receipt['baseline'], receipt['modules'][0]['known_ids']), (base, ['keep_mod.T.test_a']))

    def test_a_baseline_module_stopped_by_the_default_names_the_option(self):
        self.classify = lambda argv: False
        self.git('switch', '-q', 'main')
        self.commit('import time\ntime.sleep(60)\n', 'slow base')
        self.git('switch', '-q', '-C', 'topic')
        self.commit(self.FIXED, 'head')
        with mock.patch.object(heavy, 'LIGHT_MINUTES', 0.05):
            for options, named in (((), 1), (('--max-seconds-each', '3'), 0)):
                with self.subTest(options=options):
                    _, out, err = self.batch('--baseline', 'main', *options)
                    self.assertRegex(out, r'(?m)^=== baseline keep_mod rc=124 [0-9.]+s TIMEOUT$')
                    self.assertRegex(out, r'(?m)^=== keep_mod rc=1 ')
                    self.assertEqual(err.count('a light run that gives no time; --max-minutes-each sets'), named)

    def test_the_baseline_runs_in_the_standard_environment_and_drops_older_cache_entries(self):
        # Security review of PR 557, round 2: a baseline built with --pass-env names could be reused by a later
        # standard-environment run and mask a failure. Baseline modules now run with the standard environment only, and
        # a cache entry written before that (no `env` field) is rebuilt.
        self.git('switch', '-q', 'main')
        self.commit(self.BASE.replace('        pass\n', '        import os\n'
                                      '        self.assertFalse(os.environ.get("SYNTHETIC_FLAG"))\n'), 'env base')
        base = self.git('rev-parse', 'main')
        self.git('switch', '-q', 'topic')
        self.git('reset', '-q', '--hard', 'main')
        self.commit(self.HEAD, 'head')
        cache = self.root / 'state' / 'test-baselines'
        with mock.patch.dict(os.environ, {'SYNTHETIC_FLAG': '1'}):
            self.batch('--pass-env', 'SYNTHETIC_FLAG', '--baseline', 'main')
        [entry] = list(cache.glob('*/*'))
        self.assertEqual(entry.name, base + '.json')
        self.assertEqual(json.loads(entry.read_text())['modules'], {'keep_mod': ['keep_mod.T.test_a']})
        entry.write_text(json.dumps({'commit': base, 'modules': {'keep_mod': ['keep_mod.T.test_a', 'keep_mod.T.test_b']},
                                     'time': int(time.time())}))
        code, out, _ = self.batch('--baseline', 'main')
        self.assertEqual(code, 1, out)
        self.assertIn('=== baseline %s built: 1 known failure' % base[:12], out)
        self.assertIn('keep_mod.T.test_b KeyError', out)

    def test_a_pass_is_evidence_only_when_a_test_passed(self):
        # Code B1, security B1 of PR 557: a zero exit before any summary is no pass in the receipt.
        self.commit(self.FIXED.replace('self.fail("old 3")', 'pass'), 'green')
        self.assertEqual(self.batch()[0], 0)
        module = self.newest()['modules'][0]
        self.assertEqual((module['result'], module['complete'], module['passed_tests']), ('passed', True, 2))
        for text in ('import os\nos._exit(0)\n',
                     'import unittest\nclass T(unittest.TestCase):\n    @unittest.skip("x")\n    def test_a(self):\n        pass\n'):
            with self.subTest(text=text):  # no summary, only skips (no test at all exits 5: a failure)
                self.commit(text, 'empty')
                self.batch()
                module = self.newest()['modules'][0]
                self.assertEqual((module['result'], module['complete'], module['passed_tests']), ('passed', False, 0))

    def test_an_expected_failure_is_never_a_passing_test(self):
        # Code round 2 B1, security round 2 B1 of PR 557: "OK (expected failures=1)" alone is no evidence, and beside
        # an ordinary pass it counts only that pass.
        xfail = ('import unittest\nclass T(unittest.TestCase):\n    @unittest.expectedFailure\n'
                 '    def test_a(self):\n        self.fail("x")\n')
        self.commit(xfail, 'xfail only')
        self.batch()
        module = self.newest()['modules'][0]
        self.assertEqual((module['result'], module['complete'], module['passed_tests']), ('passed', False, 0))
        self.commit(xfail + '    def test_b(self):\n        pass\n', 'mixed')
        self.assertEqual(self.batch()[0], 0)
        module = self.newest()['modules'][0]
        self.assertEqual((module['result'], module['complete'], module['passed_tests']), ('passed', True, 1))

    def test_stdout_never_displaces_the_failure_evidence(self):
        # Code B4 of PR 557: 100 KiB of stdout after the summary leaves the stderr evidence whole, so a baseline-only
        # failure stays baseline-only.
        self.commit(self.FIXED + 'import atexit\natexit.register(lambda: print("n" * 100 * 1024))\n', 'noisy')
        code, out, _ = self.batch('--baseline', 'main')
        self.assertEqual(code, 0, out)
        self.assertIn('new failures: 0 in 0 clusters; baseline failures: 1', out)

    def test_head_modules_run_at_the_top_level_and_the_receipt_binds_the_launch(self):
        # Security B3 of PR 557: a caller's nested folder with a module of the same name, and extra environment names.
        self.commit(self.HEAD, 'head')
        (self.repo / 'sub').mkdir()
        (self.repo / 'sub' / 'keep_mod.py').write_text('import unittest\n')
        self.git('add', 'sub/keep_mod.py')
        self.git('commit', '-q', '-m', 'shadow')
        os.chdir(self.repo / 'sub')
        code, _, _ = self.batch()
        self.assertEqual(code, 1)  # the top-level module ran, not the empty one beside the caller
        receipt = self.newest()
        self.assertEqual(receipt['modules'][0]['failed_ids'], ['keep_mod.T.test_a', 'keep_mod.T.test_b'])
        self.assertEqual((receipt['at_top'], receipt['extra_env']), (True, False))
        with mock.patch.dict(os.environ, {'SYNTHETIC_FLAG': '1'}):
            self.batch('--pass-env', 'SYNTHETIC_FLAG')
        receipt = self.newest()
        self.assertEqual((receipt['at_top'], receipt['extra_env']), (True, True))

    def test_an_unknown_baseline_ref_is_refused_before_admission(self):
        code, out, err = self.batch('--baseline', 'nowhere')
        self.assertEqual(code, 2)
        self.assertIn('--baseline', err)
        self.assertEqual(out, '')
        code, _, _ = self.batch('--baseline', 'main..topic')
        self.assertEqual(code, 2)


class GroupMemoryTest(unittest.TestCase):
    def test_linux_sums_only_members_and_rejects_incomplete_snapshots(self):
        for snapshot, result in (
                ((0, '81 1000000\n42 32\n42 64\n'), 96 * 1024),
                ((0, '42 0\n'), 0), ((0, '81 3\n'), None),
                ((0, '42 32\n42 -1\n'), None), ((1, '42 32\n'), None), (None, None)):
            with self.subTest(snapshot=snapshot), mock.patch.object(heavy.sys, 'platform', 'linux'), \
                    mock.patch.object(heavy, 'bounded_output', return_value=snapshot) as read:
                self.assertEqual(heavy.group_rss_bytes(42), result)
                read.assert_called_once_with([heavy.TOOLS['ps'], '-ax', '-o', 'pgid=', '-o', 'rss='])

    def test_mac_reads_only_group_members_and_refuses_a_partial_or_denied_read(self):
        import ctypes
        api = mock.Mock()
        group, workers = 42, {71: 30, 79: 50}

        def list_pids(kind, group_id, pids, size):
            self.assertEqual((kind, group_id), (2, group))
            for index, pid in enumerate(workers):
                pids[index] = pid
            return len(workers) * ctypes.sizeof(ctypes.c_int)

        def info(pid, flavor, arg, buffer, size):
            self.assertEqual(flavor, 4)  # PROC_PIDTASKINFO
            self.assertEqual(size, 96)
            # The SDK places resident size in bytes immediately after virtual size.
            ctypes.cast(buffer, ctypes.POINTER(ctypes.c_uint64))[1] = workers[pid]
            return size

        api.proc_listpids.side_effect = list_pids
        api.proc_pidinfo.side_effect = info
        with mock.patch.object(heavy.sys, 'platform', 'darwin'), mock.patch.object(ctypes, 'CDLL', return_value=api):
            self.assertEqual(heavy.group_rss_bytes(group), 80)
            api.proc_pidinfo.side_effect = PermissionError
            self.assertIsNone(heavy.group_rss_bytes(group))
            api.proc_pidinfo.reset_mock()
            api.proc_listpids.side_effect = lambda kind, group_id, pids, size: size
            self.assertIsNone(heavy.group_rss_bytes(group))
            api.proc_pidinfo.assert_not_called()


class MeasureTest(unittest.TestCase):
    def free_gb(self, text):
        with mock.patch.object(heavy.subprocess, 'run', fake_run(text)):
            return heavy.read_free_gb()

    def kernel_gb(self, pressure, memsize='17179869184\n', vm=None):
        vm = vm if vm is not None else vm_text(4031, 151654, 12391, file_backed=111892, purgeable=2)
        with mock.patch.object(heavy.subprocess, 'run', routed_run(vm, pressure, memsize)):
            return heavy.read_free_gb()

    def test_kernel_figure_is_used_and_allows_the_motivating_case(self):
        vm = vm_text(4031, 151654, 12391, file_backed=111892, purgeable=2)
        self.assertLess(self.free_gb(vm), 3.0)  # the vm_stat estimate alone refuses
        self.assertAlmostEqual(self.kernel_gb(pressure_text(31)), 0.31 * 16, places=6)
        self.assertGreaterEqual(self.kernel_gb(pressure_text(31)), heavy.DEFAULTS['memory_gb'])

    def test_low_kernel_figure_is_refused(self):
        self.assertAlmostEqual(self.kernel_gb(pressure_text(10)), 1.6, places=6)
        self.assertLess(self.kernel_gb(pressure_text(10)), heavy.DEFAULTS['memory_gb'])

    def test_bad_kernel_reading_falls_back_to_vm_stat(self):
        vm = vm_text(1000, 60000, 1000)
        expected = 62000 * 16384 / 2 ** 30
        for pressure, memsize in ((None, '17179869184'), ('garbage', '17179869184'), (pressure_text(101), '17179869184'),
                                  (pressure_text(31), 'many'), (pressure_text(31), '0')):
            self.assertAlmostEqual(self.kernel_gb(pressure, memsize, vm), expected, msg=repr((pressure, memsize)))
        with mock.patch.object(heavy.subprocess, 'run', routed_run(vm, None, error=subprocess.TimeoutExpired('x', 5))):
            self.assertAlmostEqual(heavy.read_free_gb(), expected)

    def test_kernel_programs_run_without_shell_with_a_fixed_path_and_timeout(self):
        calls = []

        def run(argv, **kwargs):
            calls.append((argv, kwargs))
            return routed_run('', pressure_text(31))(argv, **kwargs)
        with mock.patch.object(heavy.subprocess, 'run', run):
            heavy.read_free_gb()
        self.assertEqual([argv[0] for argv, _ in calls], ['/usr/bin/memory_pressure', '/usr/sbin/sysctl'])
        for _, kwargs in calls:
            self.assertEqual(kwargs['timeout'], 5)
            self.assertFalse(kwargs.get('shell', False))
            self.assertEqual(sorted(kwargs['env']), sorted(heavy.run_env.environment()))

    def test_a_purgeable_count_inside_inactive_is_not_added_again(self):
        # Purgeable and file-backed pages contained in inactive: only 152000 distinct pages, below 3 GiB.
        text = vm_text(1000, 150000, 1000, file_backed=50000, purgeable=100000)
        self.assertAlmostEqual(self.free_gb(text), 152000 * 16384 / 2 ** 30)
        self.assertLess(self.free_gb(text), 3.0)

    def test_file_cache_pages_count_as_reclaimable(self):
        # Little inactive memory but a large clean file cache: refused by the old sum, allowed now.
        text = vm_text(1000, 20000, 1000, file_backed=400000, purgeable=20000)
        old = (1000 + 20000 + 1000) * 16384 / 2 ** 30
        self.assertLess(old, 3.0)
        self.assertGreater(self.free_gb(text), 3.0)

    def test_a_machine_with_little_reclaimable_memory_is_still_refused(self):
        text = vm_text(1000, 20000, 500, file_backed=30000, purgeable=100)
        self.assertLess(self.free_gb(text), 3.0)

    def test_the_same_page_is_not_counted_twice(self):
        # File-backed pages already inside inactive + speculative add nothing.
        text = vm_text(1000, 60000, 1000, file_backed=50000, purgeable=0)
        self.assertAlmostEqual(self.free_gb(text), 62000 * 16384 / 2 ** 30)

    def test_old_vm_stat_output_without_the_optional_lines_keeps_the_old_sum(self):
        self.assertAlmostEqual(self.free_gb(vm_text(1000, 60000, 1000)), 62000 * 16384 / 2 ** 30)

    def test_pressure_level_comes_from_the_kernel_sysctl(self):
        for text, expected in (('1\n', 'normal'), ('2\n', 'warning'), ('4\n', 'critical'), ('7\n', None), ('x', None), ('', None)):
            with mock.patch.object(heavy.subprocess, 'run', fake_run(text)):
                self.assertEqual(heavy.read_pressure(), expected, text)
        with mock.patch.object(heavy.subprocess, 'run', fake_run('1\n', returncode=1)):
            self.assertIsNone(heavy.read_pressure())
        with mock.patch.object(heavy.subprocess, 'run', fake_run('', error=subprocess.TimeoutExpired('x', 5))):
            self.assertIsNone(heavy.read_pressure())
        calls = []

        def run(argv, **kwargs):
            calls.append((argv, kwargs))
            return subprocess.CompletedProcess(argv, 0, '1\n', '')
        with mock.patch.object(heavy.subprocess, 'run', run):
            heavy.read_pressure()
        self.assertEqual(calls[0][0], ['/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level'])
        self.assertEqual(calls[0][1]['timeout'], 5)
        self.assertFalse(calls[0][1].get('shell', False))

    def test_swap_out_bytes_come_from_vm_stat(self):
        text = vm_text(1, 2, 3) + 'Swapins: 9.\nSwapouts: 100.\n'
        with mock.patch.object(heavy.subprocess, 'run', fake_run(text)):
            self.assertEqual(heavy.read_swapout_bytes(), 100 * 16384)
        for bad in (vm_text(1, 2, 3), 'Swapouts: 100.\n'):
            with mock.patch.object(heavy.subprocess, 'run', fake_run(bad)):
                self.assertIsNone(heavy.read_swapout_bytes())
        with mock.patch.object(heavy.subprocess, 'run', fake_run(text, returncode=1)):
            self.assertIsNone(heavy.read_swapout_bytes())

    def test_unreadable_vm_stat_is_none(self):
        with mock.patch.object(heavy.subprocess, 'run', fake_run(vm_text(1, 2, 3), returncode=1)):
            self.assertIsNone(heavy.vm_stat_free_gb())
        self.assertIsNone(self.free_gb('nothing useful'))
        self.assertIsNone(self.free_gb(vm_text(1, 2, 3).replace('Pages free', 'Pages gone')))


class MemoryWatchTest(unittest.TestCase):
    """The pressure and swap-out gates over a window, driven by explicit times and patched readings."""

    def setUp(self):
        self.pressure, self.swapped = 'normal', 0
        for name, value in (('read_pressure', lambda: self.pressure), ('read_swapout_bytes', lambda: self.swapped),
                            ('memory_gates_available', lambda: True)):
            patcher = mock.patch.object(heavy, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.config = dict(heavy.DEFAULTS)
        self.watch = heavy.MemoryWatch()

    def at(self, now, pressure='normal', swapped_mb=0):
        self.pressure, self.swapped = pressure, None if swapped_mb is None else int(swapped_mb * 2 ** 20)
        return self.watch.reason(self.config, now)

    def test_defaults_match_the_agreed_heuristics(self):
        self.assertEqual((heavy.DEFAULTS['memory_gb'], heavy.DEFAULTS['memory_window_seconds'],
                          heavy.DEFAULTS['swapout_mb_per_second']), (4.0, 60.0, 5.0))

    def test_blocking_pressure_restarts_the_window(self):
        self.assertIn('acceptable for', self.at(0))
        self.assertIn('acceptable for', self.at(45))
        self.assertIsNone(self.at(60))
        self.assertIn('critical', self.at(75, 'critical'))
        self.assertIn('acceptable for', self.at(90))  # the pressure window starts again
        self.assertIn('acceptable for', self.at(120))
        self.assertIsNone(self.at(150))

    def test_unit_test_fallback_keeps_the_swap_window_and_restarts_after_low_memory(self):
        watch = heavy.MemoryWatch(unit_test=True)
        self.pressure = None
        self.config['memory_gb'] = self.config['unit_test_memory_gb']
        self.assertIn('acceptable for', watch.reason(self.config, 0, free=2.0))
        self.assertIn('unreadable', watch.reason(self.config, 30, free=0.1))
        self.assertIn('acceptable for 0', watch.reason(self.config, 60, free=2.0))
        self.swapped = 400 * 2 ** 20
        self.assertIn('swap-out', watch.reason(self.config, 120, free=2.0))
        self.assertIsNone(watch.reason(self.config, 180, free=2.0))

    def test_swap_out_above_the_limit_over_the_window_waits(self):
        self.at(0, swapped_mb=0)
        self.at(15, swapped_mb=400)
        reason = self.at(60, swapped_mb=400)  # 400 MB over 60 s is about 6.7 MB/s
        self.assertIn('swap-out', reason)
        self.assertIsNone(self.at(120, swapped_mb=400))  # the burst left the window

    def test_swap_out_at_or_below_the_limit_passes(self):
        self.at(0, swapped_mb=0)
        self.at(30, swapped_mb=150)
        self.assertIsNone(self.at(60, swapped_mb=300))  # exactly 5 MB/s

    def test_an_unreadable_swap_out_reading_restarts_the_window(self):
        self.at(0)
        self.assertIn('swap-out', self.at(30, swapped_mb=None))
        self.assertIn('acceptable for', self.at(60))
        self.assertIn('acceptable for', self.at(90))
        self.assertIsNone(self.at(120))

    def test_unreadable_readings_never_pass(self):
        self.assertIn('unreadable', self.at(0, pressure=None))
        self.assertIn('unreadable', self.at(100, swapped_mb=None))
        self.assertIn('unreadable', self.at(200, pressure=None))

    def test_a_tiny_window_still_needs_two_distinct_samples_for_the_rate(self):
        self.config.update(memory_window_seconds=0.0, swapout_mb_per_second=0.0)
        self.assertIn('swap-out', self.at(0, swapped_mb=0))  # one sample is no rate, never a pass
        self.assertIn('swap-out', self.at(1, swapped_mb=500))
        self.assertIsNone(self.at(2, swapped_mb=500))

    def test_readings_are_stamped_when_they_complete(self):
        clock = [0.0]
        latency = [9.0]

        def slow_pressure():
            clock[0] += latency[0] / 2
            return 'normal'

        def slow_swap():
            clock[0] += latency[0] / 2
            return int(5.5 * 2 ** 20 * max(0.0, clock[0] - 9.0))  # steady 5.5 MB/s from the first completed reading

        with mock.patch.object(heavy, 'read_pressure', slow_pressure), mock.patch.object(heavy, 'read_swapout_bytes', slow_swap), \
                mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]):
            self.watch.reason(self.config)
            self.assertEqual(self.watch.samples[-1][0], 9.0)
            latency[0] = 0.0
            for start in (24.0, 39.0, 54.0, 69.0):
                clock[0] = start
                reason = self.watch.reason(self.config)
        self.assertIn('swap-out', reason)  # 330 MB over the 60 s from 9 to 69 is 5.5 MB/s

    def test_a_counter_that_goes_backwards_restarts_the_window(self):
        self.at(0, swapped_mb=1000)
        self.assertIn('acceptable for', self.at(15, swapped_mb=0))
        self.assertIn('acceptable for', self.at(60, swapped_mb=200))
        self.assertIsNone(self.at(75, swapped_mb=200))

    def test_gates_are_off_where_the_kernel_readings_do_not_exist(self):
        with mock.patch.object(heavy, 'memory_gates_available', lambda: False):
            self.assertIsNone(self.at(0, pressure=None, swapped_mb=None))


class QueueViewTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = account(self, Path(temporary.name) / 'home')
        self.root = self.home / '.finolabs' / 'vibecode'
        self.root.mkdir(parents=True, mode=0o700)
        patch = mock.patch.dict(os.environ, {'PATH': os.environ.get('PATH', '')}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        for name, value in (('read_load', lambda: 1.0), ('read_free_gb', lambda: 8.0), ('read_pressure', lambda: 'normal')):
            patcher = mock.patch.object(heavy, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = heavy.main([*argv])
        return code, out.getvalue(), err.getvalue()

    def lock_path(self):
        return self.root / 'heavy.lock'

    def ps(self, stdout, returncode=0, error=None):
        return mock.patch.object(heavy, 'read_waiting_ps', side_effect=error,
                                 return_value=stdout if returncode == 0 else None)

    def lines(self, *commands):
        return ''.join('%d %s\n' % (900 + number, command) for number, command in enumerate(commands))

    def test_count_is_zero_when_no_wrapper_runs(self):
        with self.ps(self.lines('/bin/zsh -l', 'python3 other.py run')):
            self.assertEqual(heavy.waiting_count(), 0)
            self.assertIn('waiting: about 0', self.run_cli('status')[1])

    def test_count_is_one_for_one_waiting_wrapper_and_prints_no_command_text(self):
        secret = 'python3 -I /tmp/skills/heavy_run.py run --label topsecret -- make private-target'
        with self.ps(self.lines(secret, 'python3 -I /tmp/skills/heavy_run.py status')):
            self.assertEqual(heavy.waiting_count(), 1)
            code, out, err = self.run_cli('status')
        self.assertIn('waiting: about 1', out)
        for word in ('topsecret', 'private-target', '/tmp'):
            self.assertNotIn(word, out + err)

    def test_the_holder_is_not_counted_as_waiting(self):
        wrapper = 'python3 -I /x/heavy_run.py run -- sleep 5'
        held = os.open(self.lock_path(), os.O_RDWR | os.O_CREAT, 0o600)
        import fcntl
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            with self.ps(self.lines(wrapper, wrapper, wrapper)):
                self.assertIn('waiting: about 2', self.run_cli('status')[1])
        finally:
            os.close(held)

    def fake_programs(self, ps_body, pgrep_body='print(900)', pgrep_code=0):
        """Fake pgrep (names one candidate pid) and ps (prints its lines) as real executables."""
        for name, body in (('pgrep', '%s\nsys.exit(%d)' % (pgrep_body, pgrep_code)), ('ps', ps_body)):
            fake = self.home / name
            fake.write_text('#!%s\nimport sys, time\n%s\n' % (sys.executable, body))
            fake.chmod(0o700)
        return mock.patch.dict(heavy.TOOLS, {'ps': str(self.home / 'ps'), 'pgrep': str(self.home / 'pgrep')})

    def test_oversized_ps_reads_as_unknown_without_printing_its_output(self):
        with self.fake_programs('sys.stdout.write("synthetic-private-command " * 12000)'):
            code, out, err = self.run_cli('status')
        self.assertEqual(code, 0)
        self.assertIn('waiting: unknown', out)
        self.assertNotIn('synthetic-private-command', out + err)
        self.assertNotIn(str(self.home / 'ps'), out + err)

    def test_ps_at_the_byte_limit_still_counts_normally(self):
        with self.fake_programs('sys.stdout.write("900 python3 /x/heavy_run.py run".ljust(256 * 1024))'):
            self.assertEqual(heavy.waiting_count(), 1)

    def test_a_huge_process_list_elsewhere_does_not_hide_the_count(self):
        # The real machine printed 450 KB for a full ps. This ps prints that much unless it is asked for the
        # named pids only, and the fake pgrep rejects any pattern but the fixed one.
        ps_body = ('if sys.argv[1:] != ["-o", "pid=,command=", "-p", "900"]:\n'
                   '    sys.stdout.write("x" * (450 * 1024)); sys.exit(0)\n'
                   'sys.stdout.write("900 python3 /x/heavy_run.py run -- cmd\\n")')
        pgrep_body = ('if sys.argv[1:] != ["-f", r"heavy_run\\.py"]:\n'
                      '    sys.exit(2)\n'
                      'print(900)')
        with self.fake_programs(ps_body, pgrep_body=pgrep_body):
            self.assertEqual(heavy.waiting_count(), 1)

    def test_more_candidates_than_the_cap_read_as_unknown_not_zero(self):
        # 200 candidates still count and all 200 reach ps; 201 is unknown, never a silent cut that could
        # miss the runner. The fake ps always succeeds: it names the runner only when it receives every candidate,
        # so 201 reads as unknown because of the cap, not because ps failed.
        for count, expected in ((200, 1), (201, None)):
            pgrep_body = '; '.join('print(%d)' % pid for pid in range(1000, 1000 + count))
            ps_body = ('if sys.argv[1:4] == ["-o", "pid=,command=", "-p"] and len(sys.argv[4].split(",")) == %d:\n'
                       '    sys.stdout.write("1199 python3 /x/heavy_run.py run -- cmd\\n")' % count)
            with self.fake_programs(ps_body, pgrep_body=pgrep_body):
                self.assertEqual(heavy.waiting_count(), expected)
                if count == 201:
                    # The same fake counts all 201 once the cap allows them, so only the cap makes the arm unknown.
                    with mock.patch.object(heavy, 'PGREP_PIDS', 201):
                        self.assertEqual(heavy.waiting_count(), 1)

    def test_ps_failing_with_no_output_reads_as_unknown(self):
        with self.fake_programs('sys.exit(1)'):
            self.assertIsNone(heavy.read_waiting_ps())

    def test_pgrep_exit_one_with_unexpected_output_reads_as_unknown(self):
        with self.fake_programs('print("900 python3 /x/heavy_run.py run")', pgrep_body='print("surprise")',
                                pgrep_code=1):
            self.assertIsNone(heavy.read_waiting_ps())

    def test_no_pgrep_match_counts_zero_without_running_ps(self):
        with self.fake_programs('raise SystemExit("ps must not run")', pgrep_body='', pgrep_code=1):
            self.assertEqual(heavy.waiting_count(), 0)

    def test_a_failing_pgrep_reads_as_unknown(self):
        with self.fake_programs('print("900 python3 /x/heavy_run.py run")', pgrep_body='', pgrep_code=2):
            self.assertIsNone(heavy.waiting_count())

    def test_ps_exit_one_with_output_for_an_ended_pid_still_counts_the_rest(self):
        body = 'sys.stdout.write("900 python3 /x/heavy_run.py run -- cmd\\n"); sys.exit(1)'
        with self.fake_programs(body, pgrep_body='print(900); print(901)'):
            self.assertEqual(heavy.waiting_count(), 1)

    def test_unreadable_ps_reads_as_unknown(self):
        for case in (self.ps('', error=OSError('no ps')), self.ps('', error=TimeoutError()),
                     self.ps('boom', returncode=1),
                     self.ps('', error=subprocess.TimeoutExpired('ps', 5))):
            with case:
                self.assertIsNone(heavy.waiting_count())
                self.assertIn('waiting: unknown', self.run_cli('status')[1])

    def test_only_python_running_the_script_with_run_counts(self):
        listing = self.lines('grep -n heavy_run.py run', 'python3 -I /x/heavy_run.py run -- cmd',
                             '/usr/bin/env python3 /x/heavy_run.py run -- cmd', 'vim heavy_run.py run',
                             'python3 /x/other.py heavy_run.py run', '/bin/zsh -c ls',
                             # Homebrew Python on macOS appears with a capital P in ps.
                             '/opt/homebrew/Cellar/python@3.15/Frameworks/Python.framework/Resources/Python.app/'
                             'Contents/MacOS/Python -I /x/heavy_run.py run -- cmd')
        with self.ps(listing):
            self.assertEqual(heavy.waiting_count(), 3)
            self.assertIn('waiting: about 3', self.run_cli('status')[1])

    def test_own_process_is_not_counted(self):
        with self.ps('%d python3 -I /x/heavy_run.py run -- true\n' % os.getpid()):
            self.assertEqual(heavy.waiting_count(), 0)

    def recording_popen(self):
        real, self.children = subprocess.Popen, []

        def record(*args, **kwargs):
            child = real(*args, **kwargs)
            self.children.append(child)
            return child
        return mock.patch.object(heavy.subprocess, 'Popen', side_effect=record)

    def assert_children_cleaned_up(self, count):
        self.assertEqual(len(self.children), count)
        for child in self.children:
            self.assertIsNotNone(child.returncode)  # reaped
            self.assertTrue(child.stdout.closed)
            with self.assertRaises(ProcessLookupError):
                os.kill(child.pid, 0)

    def test_reader_kills_and_reaps_the_child_on_overflow(self):
        with self.fake_programs('sys.stdout.write("x" * (300 * 1024)); sys.stdout.flush(); time.sleep(30)'), \
                self.recording_popen():
            self.assertIsNone(heavy.read_waiting_ps())
        self.assert_children_cleaned_up(2)

    def test_reader_kills_and_reaps_the_child_on_a_select_timeout(self):
        ticks = iter([0.0] + [100.0] * 50)
        with self.fake_programs('time.sleep(30)', pgrep_body='time.sleep(30)'), self.recording_popen(), \
                mock.patch.object(heavy.time, 'monotonic', side_effect=lambda: next(ticks)):
            with self.assertRaises(TimeoutError):
                heavy.read_waiting_ps()
        self.assert_children_cleaned_up(1)

    def test_reader_cleans_up_when_reading_fails(self):
        with self.fake_programs('time.sleep(30)', pgrep_body='print(900); sys.stdout.flush(); time.sleep(30)'), \
                self.recording_popen():
            real_read = os.read

            def read(fd, size):
                if self.children:  # only the reader's own read, not Popen's start-up pipe
                    raise OSError('read failed')
                return real_read(fd, size)
            with mock.patch.object(heavy.os, 'read', side_effect=read), self.assertRaises(OSError):
                heavy.read_waiting_ps()
        self.assert_children_cleaned_up(1)

    def test_reader_returns_none_for_a_nonzero_exit_and_leaves_no_child(self):
        with self.fake_programs('sys.stdout.write("900 python3 /x/heavy_run.py run\\n"); sys.exit(3)'), \
                self.recording_popen():
            self.assertIsNone(heavy.read_waiting_ps())
        self.assert_children_cleaned_up(2)


class JobEventTest(unittest.TestCase):
    """Metric 4 (docs/specs/dashboard-metrics.md): one heavy_job event per return branch, and the queue tickets."""

    run_cli = HeavyRunTest.run_cli
    track_passes = False

    def setUp(self):
        HeavyRunTest.setUp(self)
        # The pressure window makes a real first poll wait; without the macOS gates a free machine starts at once.
        patcher = mock.patch.object(heavy, 'memory_gates_available', lambda: False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def consent(self):
        heavy.metrics_module().write_consent(90)

    def events(self):
        lines = []
        for path in sorted((self.root / 'state').glob('events-*.jsonl')):
            lines += [json.loads(line) for line in path.read_text().splitlines() if line]
        return [line for line in lines if line['event'] == 'heavy_job']

    def only(self):
        found = self.events()
        self.assertEqual(len(found), 1, found)
        return found[0]

    def tickets(self):
        return self.root / heavy.TICKETS

    def assert_event(self, event, outcome, result, last_wait, run_s='any'):
        self.assertEqual((event['outcome'], event['result'], event['last_wait']), (outcome, result, last_wait))
        self.assertEqual(event['sid'], 'cli')
        self.assertIsInstance(event['wait_s'], int)
        if run_s is None:
            self.assertIsNone(event['run_s'])
        elif run_s != 'any':
            self.assertEqual(event['run_s'], run_s)
        else:
            self.assertIsInstance(event['run_s'], int)

    def clocked(self, kinds):
        """Patch the clock and the polls: each kind in `kinds` is one poll that waits, then the resources allow."""
        clock, polls, real_sleep = [0.0], list(kinds), time.sleep

        def gate(config, watch=None):
            if polls:
                return 'busy', polls.pop(0)
            return None, None

        def sleep(seconds):
            clock[0] += seconds
            real_sleep(0.01)  # else the clock reaches the maximum run time before a slow machine starts the job
        return [mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]),
                mock.patch.object(heavy.time, 'sleep', sleep), mock.patch.object(heavy, 'resource_wait_kind', gate)]

    def test_each_return_branch_records_one_event(self):
        self.consent()
        cases = [
            (('--', sys.executable, '-c', 'pass'), 0, ('ran', 'ok', 'none')),
            (('--', sys.executable, '-c', 'raise SystemExit(7)'), 7, ('ran', 'failed', 'none')),
            (('--', sys.executable, '-c', 'raise SystemExit(124)'), 124, ('ran', 'failed', 'none')),
            (('--', sys.executable, '-c', 'raise SystemExit(127)'), 127, ('ran', 'failed', 'none')),
            (('--max-seconds', '0.2', '--', 'sleep', '5'), 124, ('ran', 'stopped', 'none')),
            (('--', str(self.root / 'no-such-program')), 127, ('ran', 'start-failed', 'none')),
            (('--', 'docker', 'run', '-d', 'image'), 64, ('denied', 'detached', 'none')),
        ]
        for argv, code, expected in cases:
            with self.subTest(argv=argv):
                for path in (self.root / 'state').glob('events-*.jsonl'):
                    path.unlink()
                self.assertEqual(self.run_cli('run', *argv)[0], code)
                event = self.only()
                self.assert_event(event, *expected, run_s=0 if expected[1] == 'start-failed' else (
                    None if expected[0] == 'denied' else 'any'))
                if expected[0] == 'denied':
                    self.assertEqual((event['wait_s'], event['queue']), (0, None))
                else:
                    self.assertEqual(event['queue'], 0)
                    self.assertEqual(list(self.tickets().iterdir()), [])

    def test_an_already_passed_command_records_a_refusal_at_either_check(self):
        self.consent()
        for answers in ([True], [False, True]):
            with self.subTest(answers=answers):
                for path in (self.root / 'state').glob('events-*.jsonl'):
                    path.unlink()
                with mock.patch.object(heavy, 'refuse_repeat', side_effect=answers):
                    self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 76)
                self.assert_event(self.only(), 'denied', 'already-passed', 'none', run_s=None)

    def test_a_pause_at_entry_records_no_wait(self):
        self.consent()
        with mock.patch.object(heavy, 'pause_active', lambda: True):
            self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 77)
        event = self.only()
        self.assert_event(event, 'denied', 'paused', 'none', run_s=None)
        self.assertEqual(event['wait_s'], 0)

    def test_a_pause_at_the_second_check_records_its_wait_and_kind(self):
        self.consent()
        answers = iter([False, True])
        patches = self.clocked(['memory', 'memory', 'lock'])
        with patches[0], patches[1], patches[2], mock.patch.object(heavy, 'pause_active', lambda: next(answers)):
            self.assertEqual(self.run_cli('run', '--wait-seconds', '100', '--', sys.executable, '-c', 'pass', poll='2')[0], 77)
        event = self.only()
        self.assert_event(event, 'denied', 'paused', 'lock', run_s=None)
        self.assertEqual(event['wait_s'], 6)
        self.assertEqual(list(self.tickets().iterdir()), [])

    def test_an_unsafe_lock_records_a_refusal(self):
        self.consent()
        with mock.patch.object(heavy, 'open_lock', side_effect=heavy.Refused('lock location refused')):
            self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 78)
        event = self.only()
        self.assert_event(event, 'denied', 'unsafe-lock', 'none', run_s=None)
        self.assertEqual(event['wait_s'], 0)

    def test_give_ups_name_their_last_wait(self):
        self.consent()
        for attribute, value, outcome, kind in (('free', 0.5, 'gave-up-memory', 'memory'),
                                                ('load', 30.0, 'gave-up-timeout', 'load')):
            with self.subTest(kind=kind):
                for path in (self.root / 'state').glob('events-*.jsonl'):
                    path.unlink()
                setattr(self, attribute, value)
                self.assertEqual(self.run_cli('run', '--wait-seconds', '0.1', '--', sys.executable, '-c', 'pass')[0], 75)
                self.assert_event(self.only(), outcome, 'none', kind, run_s=None)
                self.load, self.free = 1.0, 8.0
                self.assertEqual(list(self.tickets().iterdir()), [])

    def test_a_job_that_waited_for_memory_then_ran_keeps_memory(self):
        self.consent()
        patches = self.clocked(['memory'])
        with patches[0], patches[1], patches[2]:
            self.assertEqual(self.run_cli('run', '--wait-seconds', '100', '--', sys.executable, '-c', 'pass', poll='3')[0], 0)
        event = self.only()
        self.assert_event(event, 'ran', 'ok', 'memory')
        self.assertEqual(event['wait_s'], 3)

    def test_a_completed_run_records_its_known_duration(self):
        # PR 425: a run that records 0 for every completed job would pass the integer checks above. Three polls of a
        # stand-in child, each followed by a 15-second sleep on a patched clock, make a 45-second run.
        self.consent()
        clock, polls = [0.0], iter([None, None, None, 0])
        child = mock.Mock(pid=4242424)  # never signalled: the group is reported gone

        def sleep(seconds):
            clock[0] += 15
        with mock.patch.object(heavy.time, 'monotonic', lambda: clock[0]), mock.patch.object(heavy.time, 'sleep', sleep), \
                mock.patch.object(heavy, 'resource_wait_kind', lambda config, watch=None: (None, None)), \
                mock.patch.object(heavy, 'group_alive', lambda group: False), \
                mock.patch.object(child, 'poll', lambda: next(polls)), \
                mock.patch.object(heavy.subprocess, 'Popen', return_value=child), \
                mock.patch.object(heavy.signal, 'signal'):  # no handler may signal the stand-in's group later
            self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)
        event = self.only()
        self.assert_event(event, 'ran', 'ok', 'none', run_s=45)
        self.assertEqual(event['wait_s'], 0)

    def test_bad_usage_records_nothing(self):
        self.consent()
        self.assertEqual(self.run_cli('run', '--label', 'bad/label', '--', sys.executable, '-c', 'pass')[0], 2)
        self.assertEqual(self.events(), [])

    def test_the_stored_line_holds_no_label_command_or_executable(self):
        self.consent()
        self.assertEqual(self.run_cli('run', '--label', 'zzlabelzz', '--', sys.executable, '-c', 'pass  # zzcommandzz')[0], 0)
        self.only()
        text = ''.join(path.read_text() for path in (self.root / 'state').glob('events-*.jsonl'))
        for word in ('zzlabelzz', 'zzcommandzz', os.path.basename(sys.executable)):
            self.assertNotIn(word, text)

    def test_a_recording_failure_keeps_the_exit_status(self):
        self.consent()
        with mock.patch.object(heavy.metrics_module(), 'record_command', side_effect=RuntimeError('boom')):
            code, out, err = self.run_cli('run', '--', sys.executable, '-c', 'raise SystemExit(7)')
        self.assertEqual(code, 7)
        self.assertNotIn('boom', out + err)

    def test_the_write_goes_through_the_checked_command_writer(self):
        self.consent()
        metrics = heavy.metrics_module()
        with mock.patch.object(metrics, 'record', side_effect=AssertionError('record')), \
                mock.patch.object(metrics, 'append', side_effect=AssertionError('append')):
            self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)
        self.only()

    def test_an_unsafe_month_file_leaves_output_and_status_unchanged(self):
        self.consent()
        state = self.root / 'state'
        month = state / ('events-%s.jsonl' % heavy.metrics_module().now().strftime('%Y-%m'))
        target = self.root / 'elsewhere'
        target.write_text('')
        command = ('--', sys.executable, '-c', 'print("out"); raise SystemExit(3)')
        for kind in ('fifo', 'symlink', 'mode'):
            with self.subTest(kind=kind):
                if month.exists() or month.is_symlink():
                    month.unlink()
                if kind == 'fifo':
                    os.mkfifo(month, 0o600)
                elif kind == 'symlink':
                    month.symlink_to(target)
                else:
                    month.write_text('')
                    month.chmod(0o644)
                child = subprocess.run(
                    [sys.executable, '-c', 'import sys, pwd, types; sys.path.insert(0, %r); '
                     'pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_dir=%r); import heavy_run as h; '
                     'h.read_load = lambda: 1.0; h.read_free_gb = lambda: 8.0; h.memory_gates_available = lambda: False; '
                     'sys.exit(h.main(%r))' % (str(SCRIPTS), str(self.home), ['--poll', '0.02', 'run', *command])],
                    env={'PATH': os.environ['PATH']}, capture_output=True, text=True, timeout=20)
                self.assertEqual((child.returncode, child.stdout), (3, 'out\n'))
                self.assertEqual(target.read_text(), '')
                if kind == 'mode':
                    self.assertEqual(month.read_text(), '')

    def test_without_consent_no_ticket_and_no_event(self):
        self.assertEqual(heavy.enqueue(), (None, None))
        self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)
        self.assertFalse(self.tickets().exists())
        self.assertEqual(self.events(), [])

    def test_the_off_rule_writes_no_ticket_and_no_event_even_with_consent(self):
        self.consent()
        for name, value in (('FNL_METRICS', 'off'), ('FNL_METRICS', 'OFF'), ('FNL_STATE_DIR', str(self.home / 'other')),
                            ('FNL_STATE_DIR', '')):
            with self.subTest(name=name, value=value), mock.patch.dict(os.environ, {name: value}):
                self.assertEqual(heavy.enqueue(), (None, None))
                self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)
                self.assertFalse(self.tickets().exists())
                self.assertEqual(self.events(), [])

    def test_the_ticket_is_gone_after_start_and_its_queue_is_recorded(self):
        self.consent()
        self.tickets().mkdir(mode=0o700)
        live = self.tickets() / str(os.getppid())
        live.touch(mode=0o600)
        seen = []
        real = heavy.subprocess.Popen

        def popen(*args, **kwargs):
            seen.append(sorted(path.name for path in self.tickets().iterdir()))
            return real(*args, **kwargs)
        with mock.patch.object(heavy.subprocess, 'Popen', side_effect=popen):
            self.assertEqual(self.run_cli('run', '--', sys.executable, '-c', 'pass')[0], 0)
        self.assertEqual(seen, [[live.name]])
        self.assertEqual(self.only()['queue'], 1)

    def dead_pid(self):
        child = subprocess.Popen([sys.executable, '-c', 'pass'])
        child.wait()
        return child.pid

    def test_queue_counts_live_tickets_prunes_dead_ones_and_leaves_the_rest(self):
        self.consent()
        folder = self.tickets()
        folder.mkdir(mode=0o700)
        sleeper = subprocess.Popen(['sleep', '30'])
        self.addCleanup(lambda: (sleeper.kill(), sleeper.wait()))
        for pid in (os.getppid(), sleeper.pid):
            (folder / str(pid)).touch(mode=0o600)
        dead = folder / str(self.dead_pid())
        dead.touch(mode=0o600)
        kept = ['abc', '12\n', '١٢', '0123']
        for name in kept:
            (folder / name).touch(mode=0o600)
        other = self.home / 'target'
        other.touch(mode=0o600)
        (folder / '4000001').symlink_to(other)
        (folder / '4000002').write_text('x')
        (folder / '4000002').chmod(0o600)
        (folder / '4000003').touch(mode=0o644)
        (folder / '4000003').chmod(0o644)
        kept += ['4000001', '4000002', '4000003']
        queue, ticket = heavy.enqueue()
        try:
            self.assertEqual(queue, 2)
            self.assertFalse(dead.exists())
            for name in kept:
                self.assertTrue(os.path.lexists(folder / name), name)
            self.assertTrue((folder / str(os.getpid())).exists())
        finally:
            heavy.dequeue(ticket)
        self.assertFalse((folder / str(os.getpid())).exists())

    def test_a_replaced_dead_ticket_is_left_alone(self):
        self.consent()
        folder = self.tickets()
        folder.mkdir(mode=0o700)
        name = str(self.dead_pid())
        (folder / name).touch(mode=0o600)
        real, calls = os.stat, []

        def stat(path, *args, **kwargs):
            if path == name and kwargs.get('dir_fd') is not None:
                calls.append(path)
                if len(calls) == 2:  # between the two checks another file takes the name
                    (folder / 'swap').touch(mode=0o600)
                    os.replace(folder / 'swap', folder / name)
            return real(path, *args, **kwargs)
        with mock.patch.object(heavy.os, 'stat', side_effect=stat):
            queue, ticket = heavy.enqueue()
        heavy.dequeue(ticket)
        self.assertEqual(queue, 0)
        self.assertTrue((folder / name).exists())

    def test_queue_is_unknown_at_the_201st_entry(self):
        self.consent()
        folder = self.tickets()
        folder.mkdir(mode=0o700)
        for number in range(201):
            (folder / ('n%d' % number)).touch(mode=0o600)
        queue, ticket = heavy.enqueue()
        heavy.dequeue(ticket)
        self.assertIsNone(queue)
        self.assertIsNotNone(ticket)

    def test_the_scan_stops_at_the_201st_entry(self):
        self.consent()
        reached = []

        class Entries:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def __iter__(self):
                for number in range(1, 203):
                    if number == 202:
                        reached.append(number)
                        raise AssertionError('entry 202 reached')
                    yield types.SimpleNamespace(name='n%d' % number)
        with mock.patch.object(heavy.os, 'scandir', lambda fd: Entries()):
            queue, ticket = heavy.enqueue()
        heavy.dequeue(ticket)
        self.assertIsNone(queue)
        self.assertEqual(reached, [])

    def test_an_unsafe_ticket_folder_is_refused(self):
        self.consent()
        elsewhere = self.home / 'elsewhere'
        elsewhere.mkdir(mode=0o700)
        self.tickets().symlink_to(elsewhere)
        self.assertEqual(heavy.enqueue(), (None, None))
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.tickets().unlink()
        self.tickets().mkdir(mode=0o700)
        self.tickets().chmod(0o750)
        self.assertEqual(heavy.enqueue(), (None, None))
        self.assertEqual(list(self.tickets().iterdir()), [])

    def test_the_two_copies_stay_equal(self):
        self.assertEqual((ROOT / 'skills/verify/scripts/heavy_run.py').read_bytes(),
                         (ROOT / 'skills/delegate/scripts/heavy_run.py').read_bytes())


if __name__ == '__main__':
    unittest.main()
