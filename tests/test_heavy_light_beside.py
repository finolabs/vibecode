"""Light runs beside one heavy job of another repository: real wrappers on a temporary lock folder, synthetic readings."""
import fcntl
import json
import os
import signal
import subprocess
import sys
import unittest
from unittest import mock

from tests.test_heavy_run import SlotProcesses, heavy
import pause

BESIDE = 'light run beside a heavy job'
SHARED = 'second heavy lock: shared by light runs that started beside a heavy job'
MAIN_SHARED = 'heavy lock: shared by light runs that started beside a heavy job'
WAITING = 'a heavy job is waiting for the lock'
NO_MARKS = 'h.announce_waiting = lambda *a, **k: None\n'  # a heavy start that reaches the locks themselves


class LightBesideTest(SlotProcesses):
    def setUp(self):
        super().setUp()
        self.one, self.two, self.three = (self.repo(name) for name in ('one', 'two', 'three'))

    def heavy_job(self, name='first', repo=None, lock='heavy.lock', **options):
        job = self.start(name, repo or self.one, **options)
        self.running(job, lock)
        return job

    def left_job(self, name='left', **options):
        """A heavy job of repository three that holds the second lock after the job on the main lock ended."""
        first = self.heavy_job(name + '-first')
        left = self.heavy_job(name, self.three, 'heavy-2.lock', **options)
        self.finish(first)
        return left

    def light_job(self, name='light', repo=None, slot=1, **options):
        job = self.start(name, repo or self.two, light=True, **options)
        self.running(job, 'light-%d.lock' % slot)
        return job

    def refused(self, reason, name='refused', repo=None, **options):
        """A light run that reaches its short wait cap without a start and names `reason`."""
        wrapper, ready, _, stderr = self.start(name, repo or self.two, light=True, wait=0.6, **options)
        self.assertEqual(wrapper.wait(timeout=20), 75, stderr.read_text())
        self.assertFalse(ready.exists())
        self.assertIn('no test ran: ' + reason, stderr.read_text())
        return stderr.read_text()

    def exclusive(self, name):
        """Whether the lock can be taken alone, as a heavy start takes it."""
        fd = os.open(self.root / name, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            return heavy.try_exclusive(fd)
        finally:
            os.close(fd)

    def hold_at(self, call, tag, *, after=False):
        """Setup code that stops a wrapper at its first `call` until the test lets it go on, with both files."""
        reached, proceed = self.root / (tag + '.reached'), self.root / (tag + '.proceed')
        self.addCleanup(proceed.touch)
        wait = ('    if not Path(%r).exists():\n        Path(%r).touch()\n'
                '        while not Path(%r).exists(): time.sleep(0.01)\n' % ((str(reached),) * 2 + (str(proceed),)))
        run = '    result = held_call(*a, **k)\n'
        return ('import time\nfrom pathlib import Path\nheld_call = %s\ndef held(*a, **k):\n%s    return result\n%s = held\n'
                % (call, run + wait if after else wait + run, call)), reached, proceed

    # Rule 1 and 2

    def test_light_runs_share_the_second_lock_up_to_the_light_slots(self):
        (self.root / 'host.md').write_text('## Heavy jobs\n- Light slots: 2\n')
        first = self.heavy_job()
        lights = [self.light_job('light-a', free=12), self.light_job('light-b', self.three, slot=2)]
        self.assertIsNone(first[0].poll())
        self.assertFalse(self.exclusive('heavy-2.lock'))
        self.assertEqual(heavy.lock_state('heavy-2.lock'), 'free')  # shared, not held by a heavy job
        self.refused('all 2 light slots are in use')
        for job in (*lights, first):
            self.finish(job)
        self.assertTrue(self.exclusive('heavy-2.lock'))
        self.assertEqual((self.root / 'light-1.lock').read_bytes(), b'')

    def test_the_command_inherits_the_second_lock_and_its_slot_read_only(self):
        first, report = self.heavy_job(), self.root / 'report.json'
        command = ('import fcntl, json, os\nroot, seen = %r, []\n'
                   'files = {os.stat(os.path.join(root, n)).st_ino: n for n in os.listdir(root) if n.endswith(".lock")}\n'
                   'for fd in range(256):\n    try: info = os.fstat(fd)\n    except OSError: continue\n'
                   '    if info.st_ino in files:\n'
                   '        seen.append([files[info.st_ino], fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE])\n'
                   'open(%r, "w").write(json.dumps(sorted(seen)))\n' % (str(self.root), str(report)))
        light = self.start('light', self.two, light=True, command=command)
        self.assertEqual(light[0].wait(timeout=20), 0, light[3].read_text())
        self.assertEqual(json.loads(report.read_text()), [['heavy-2.lock', os.O_RDONLY], ['light-1.lock', os.O_RDONLY]])
        self.finish(first)

    def test_each_missing_condition_keeps_the_light_run_waiting_with_its_reason(self):
        for start, repo in ((self.heavy_job, self.one), (self.left_job, self.three)):
            with self.subTest(job=start.__name__):
                self.check_each_condition(start(), repo, start.__name__)

    def check_each_condition(self, first, repo, tag):
        # The ordinary gate sees a good reading; the one taken again at the start is worse.
        lower = ('actual = h.second_job_wait\ndef check(*a, **k):\n    kept = h.read_free_gb, h.read_load\n    h.%s\n'
                 '    try: return actual(*a, **k)\n    finally: h.read_free_gb, h.read_load = kept\n'
                 'h.second_job_wait = check\n')
        cases = {
            'must be from a different repository': {'repo': repo},
            'needs both repository codes': {'repo': self.home},
            'needs 12.0 GB free memory (11.0 GB free)': {'setup': lower % 'read_free_gb = lambda: 11'},
            'needs a free memory reading': {'setup': 'h.memory_gates_available = lambda: False\n'
                                                     + lower % 'read_free_gb = lambda: None'},
            'load 16.0 is above 15.0': {'setup': lower % 'read_load = lambda: 16.0'},
        }
        for index, (reason, options) in enumerate(cases.items()):
            with self.subTest(reason=reason):
                text = self.refused(BESIDE, name='%s-%d' % (tag, index), **options)
                self.assertIn(reason, text.splitlines()[-1])
                whose = {repo: 'this', self.home: 'an unknown'}.get(options.get('repo'), 'another')
                self.assertRegex(text, r'\(holder: .*, [0-9]+ s running, %s repository\)\n$' % whose)
                self.assertIn(reason, ''.join(text.splitlines()[:-1]))  # the waiting lines name it too
        (self.root / 'host.md').write_text('## Heavy jobs\n- Memory minimum GB: 14\n')
        text = self.refused(BESIDE, name=tag + '-configured', free=13, setup='h.plain_unit_test = lambda argv: True\n')
        self.assertIn('needs 14.0 GB free memory (13.0 GB free)', text)
        (self.root / 'host.md').unlink()
        self.finish(self.light_job(tag + '-light'))  # with every condition met it starts
        self.finish(first)

    def test_a_young_heavy_job_and_a_doubtful_holder_record_keep_light_runs_waiting(self):
        for start, path in ((self.heavy_job, self.lock_path()), (self.left_job, self.root / 'heavy-2.lock')):
            with self.subTest(job=start.__name__):
                self.check_doubtful_jobs(start, path, start.__name__)

    def check_doubtful_jobs(self, start, path, tag):
        first = start(tag + '-young', age=False)
        self.assertIn('waits until the other job has run for 60 s', self.refused(BESIDE, name=tag + '-refused'))
        self.finish(first)
        first = start(tag + '-again')
        record = json.loads(path.read_text())
        for index, text in enumerate(('', '{"v":1,', json.dumps({**record, 'heavy': False}),
                                      json.dumps({**record, 'child': None}))):
            with self.subTest(record=index):
                path.write_text(text)
                self.refused(heavy.HEAVY_HELD, name='%s-doubt-%d' % (tag, index), setup='h.heavy_pending = lambda *a: False\n')
                self.refused(WAITING, name='%s-marked-%d' % (tag, index))  # the holder's own mark is unexplained without its record
        self.finish(first)

    def test_two_heavy_jobs_keep_light_runs_waiting(self):
        first, second = self.heavy_job(), self.heavy_job('second', self.three, 'heavy-2.lock')
        self.refused('the first and second heavy slots are in use')
        self.finish(second)
        self.finish(self.light_job())
        self.finish(first)

    @unittest.skipUnless(sys.platform == 'darwin', 'the reading exists on macOS only')
    def test_a_holder_is_read_where_the_sandbox_refuses_ps(self):
        # A delegated run cannot start the set-user-ID `ps`; without the holder's age no light run starts beside it.
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], start_new_session=True)
        self.addCleanup(self.stop, child)
        gone = subprocess.Popen(['true'])
        gone.wait()
        fd = heavy.open_lock()
        self.addCleanup(os.close, fd)
        with mock.patch.dict(heavy.TOOLS, {'ps': str(self.root / 'refused')}):
            self.assertIn(heavy.process_age(child.pid), range(10))
            self.assertIsNone(heavy.process_age(gone.pid))
            record = {**heavy.source('job', ['sleep'], 60, child=child.pid, heavy=True), 'pid': child.pid}
            heavy.record(fd, record)
            self.assertEqual(heavy.running_peer(fd), record)
            heavy.record(fd, {**record, 'started': record['started'] - 60})  # a recycled pid: started after the record
            self.assertIsNone(heavy.running_peer(fd))

    # Rule 2, the race for the second lock

    def test_a_race_for_the_second_lock_starts_exactly_one_kind(self):
        first = self.heavy_job()
        no_marks = 'h.announce_waiting = lambda *a, **k: None\n'  # both reach the lock itself
        for index, extra in enumerate(('', no_marks, no_marks)):
            with self.subTest(index=index):
                gate = self.root / ('gate-%d' % index)
                self.addCleanup(gate.touch)
                setup = ('import time; from pathlib import Path\nPath(%r + str(h.os.getpid())).touch()\n'
                         'while not Path(%r).exists(): time.sleep(0.001)\n' % (str(gate) + '-', str(gate)))
                jobs = [self.start('light-%d' % index, self.two, light=True, setup=extra + setup),
                        self.start('heavy-%d' % index, self.three, setup=extra + setup)]
                self.wait_for(lambda: len(list(self.root.glob(gate.name + '-*'))) == 2, 'the contenders did not start')
                gate.touch()
                self.wait_for(lambda: any(job[1].exists() for job in jobs), lambda: [job[3].read_text() for job in jobs])
                winner = next(job for job in jobs if job[1].exists())
                loser = next(job for job in jobs if job is not winner)
                self.running(winner, 'light-1.lock' if winner is jobs[0] else 'heavy-2.lock')
                self.waiting(loser, 'waiting on lock;')
                self.finish(winner)
                self.running(loser, 'light-1.lock' if loser is jobs[0] else 'heavy-2.lock')
                self.finish(loser)
        self.finish(first)

    def test_either_kind_in_admission_keeps_the_other_out(self):
        first = self.heavy_job()
        for light in (True, False):
            with self.subTest(admitting='light' if light else 'heavy'):
                hold, reached, proceed = self.hold_at('h.second_job_wait', 'admitting-%d' % light)
                job = self.start('holder-%d' % light, self.two, light=light,
                                 setup='h.announce_waiting = lambda *a, **k: None\n' + hold)
                self.wait_for(reached.exists, lambda: job[3].read_text())
                if light:
                    other = self.start('other', self.three, setup='h.announce_waiting = lambda *a, **k: None\n')
                    self.waiting(other, 'waiting on lock;')
                    self.assertEqual(heavy.lock_state('heavy-2.lock'), 'free')
                    other[0].kill()
                    other[0].wait()
                else:
                    self.refused('the first and second heavy slots are in use', repo=self.three,
                                 setup='h.heavy_pending = lambda *a: False\n')
                proceed.touch()
                self.running(job, 'light-1.lock' if light else 'heavy-2.lock')
                self.finish(job)
        self.finish(first)

    def test_a_heavy_job_that_ends_during_a_light_admission_does_not_leave_two_kinds_running(self):
        first = self.heavy_job()
        hold, reached, proceed = self.hold_at('h.second_job_wait', 'late', after=True)
        light = self.start('light', self.two, light=True, setup=hold)
        self.wait_for(reached.exists, lambda: light[3].read_text())
        self.finish(first)
        config, watch = heavy.limits(), None
        fd = heavy.open_lock()
        self.addCleanup(os.close, fd)
        self.assertEqual(heavy.take_heavy(fd, config, watch, True), (heavy.LIGHT_HELD, 'lock', None))
        proceed.touch()
        self.running(light, 'light-1.lock')
        self.assertFalse(self.exclusive('heavy.lock'))  # it started as an ordinary light run
        self.assertTrue(self.exclusive('heavy-2.lock'))
        self.finish(light)

    # Beside the job left on the second lock

    def test_a_light_run_starts_beside_the_job_left_on_the_second_lock(self):
        left, report = self.left_job(), self.root / 'report.json'
        lights = [self.light_job('light-a', free=12), self.light_job('light-b', slot=2)]
        self.assertIsNone(left[0].poll())
        self.assertFalse(self.exclusive('heavy.lock'))  # so a heavy job of an older version, which knows this lock alone, waits
        self.assertEqual(heavy.lock_state('heavy.lock'), 'free')  # shared, not held by a heavy job
        for job in lights:
            self.finish(job)
        self.assertTrue(self.exclusive('heavy.lock'))
        probe = ('import fcntl, json, os\nroot, seen = %r, []\n'
                 'files = {os.stat(os.path.join(root, n)).st_ino: n for n in os.listdir(root) if n.endswith(".lock")}\n'
                 'for fd in range(256):\n    try: info = os.fstat(fd)\n    except OSError: continue\n'
                 '    if info.st_ino in files:\n'
                 '        seen.append([files[info.st_ino], fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE])\n'
                 'open(%r, "w").write(json.dumps(sorted(seen)))\n' % (str(self.root), str(report)))
        light = self.start('probe', self.two, light=True, command=probe)
        self.assertEqual(light[0].wait(timeout=20), 0, light[3].read_text())
        self.assertEqual(json.loads(report.read_text()), [['heavy.lock', os.O_RDONLY], ['light-1.lock', os.O_RDONLY]])
        self.finish(left)

    def test_no_heavy_job_starts_while_light_runs_share_the_main_lock(self):
        left, light = self.left_job(), self.light_job()
        fd = heavy.open_lock()
        self.addCleanup(os.close, fd)
        self.assertEqual(heavy.take_heavy(fd, heavy.limits(), None, True), (heavy.LIGHT_HELD, 'lock', None))
        third = self.start('third', self.one)
        self.waiting(third, 'waiting on lock;')
        self.refused(WAITING, name='later')  # the waiter stops new light runs
        self.finish(left)  # now neither lock is held by a heavy job, and the light run still shares the main one
        self.assertEqual(heavy.take_heavy(fd, heavy.limits(), None, True), (heavy.LIGHT_HELD, 'lock', None))
        self.assertFalse(third[1].exists())
        self.finish(light)
        self.running(third, 'heavy.lock')
        self.finish(third)

    def test_a_light_admission_beside_the_job_left_keeps_a_heavy_start_out(self):
        for ends in (False, True):
            with self.subTest(job_ends_during_the_admission=ends):
                left = self.left_job('left-%d' % ends)
                hold, reached, proceed = self.hold_at('h.second_job_wait', 'admitting-%d' % ends, after=True)
                light = self.start('light-%d' % ends, self.two, light=True, setup=hold)
                self.wait_for(reached.exists, lambda: light[3].read_text())
                if ends:
                    self.finish(left)
                other = self.start('other-%d' % ends, self.one, setup=NO_MARKS)
                self.waiting(other, 'waiting on lock;')
                proceed.touch()
                self.running(light, 'light-1.lock')
                self.assertFalse(other[1].exists())
                self.finish(light)
                self.running(other, 'heavy.lock')
                self.finish(other)
                if not ends:
                    self.finish(left)

    def test_a_heavy_admission_beside_the_job_left_keeps_light_runs_out(self):
        left = self.left_job()
        hold, reached, proceed = self.hold_at('h.primary_wait', 'heavy')
        third = self.start('third', self.one, setup=NO_MARKS + hold)
        self.wait_for(reached.exists, lambda: third[3].read_text())
        no_pending = 'h.heavy_pending = lambda *a: False\n'
        self.refused(heavy.HEAVY_HELD, name='during', setup=no_pending)
        proceed.touch()
        self.running(third, 'heavy.lock')
        self.refused('the first and second heavy slots are in use', name='after', setup=no_pending)
        self.finish(third)
        self.finish(self.light_job())  # the job on the second lock is the only one again
        self.finish(left)

    def test_a_waiter_behind_the_job_left_stops_light_runs_only_once_that_job_ends(self):
        left = self.left_job()
        shard = self.start('shard', self.three)
        self.waiting(shard, 'second heavy job must be from a different repository')
        light = self.light_job()
        self.finish(left)
        self.refused(WAITING, name='later')
        self.assertFalse(shard[1].exists())
        self.finish(light)
        self.running(shard, 'heavy.lock')
        self.finish(shard)

    def test_a_light_run_gives_way_when_the_job_that_explained_a_waiter_ends_during_its_admission(self):
        left = self.left_job()
        shard = self.start('shard', self.three)
        self.waiting(shard, 'second heavy job must be from a different repository')
        hold, reached, proceed = self.hold_at('h.second_job_wait', 'late', after=True)
        light = self.start('light', self.two, light=True, setup=hold)
        self.wait_for(reached.exists, lambda: light[3].read_text())
        self.finish(left)
        proceed.touch()
        self.running(shard, 'heavy.lock')
        self.assertFalse(light[1].exists())
        self.finish(shard)
        self.running(light, 'light-1.lock')
        self.finish(light)

    def test_a_waiter_of_another_repository_stops_light_runs_beside_the_job_left(self):
        left = self.left_job()
        third = self.start('third', self.one, free=11)
        self.waiting(third, 'needs 12.0 GB free memory')
        self.refused(WAITING)
        third[0].kill()
        third[0].wait()
        self.finish(self.light_job())
        self.finish(left)

    def test_a_group_left_by_a_killed_light_wrapper_keeps_heavy_jobs_out(self):
        for closed in (False, True):
            with self.subTest(descriptors_closed=closed):
                tag = 'killed-%d' % closed
                left, release = self.left_job(tag), self.root / (tag + '-end')
                self.addCleanup(release.touch)
                command = ('import os, time\nfrom pathlib import Path\n' + ('os.closerange(3, 256)\n' if closed else '')
                           + 'Path(%r).touch()\nwhile not Path(%r).exists(): time.sleep(0.01)\n'
                           % (str(self.root / (tag + '-light.ready')), str(release)))
                light = self.light_job(tag + '-light', command=command)
                light[0].kill()
                light[0].wait()
                self.assertEqual(self.exclusive('heavy.lock'), closed)
                third = self.start(tag + '-third', self.one)
                self.waiting(third, 'waiting on orphan;' if closed else 'waiting on lock;')
                release.touch()
                self.running(third, 'heavy.lock')
                self.finish(third)
                self.finish(left)

    # Rule 3

    def test_a_heavy_job_of_a_third_repository_starts_after_the_running_light_runs_only(self):
        first, light = self.heavy_job(), self.light_job()
        third = self.start('third', self.three)
        self.waiting(third, 'waiting on lock;')
        self.refused(WAITING, name='later')
        later = self.start('last', self.two, light=True)
        self.finish(light)
        self.running(third, 'heavy-2.lock')
        self.assertFalse(later[1].exists())
        self.finish(third)
        self.running(later, 'light-1.lock')
        self.finish(later)
        self.finish(first)

    def test_a_heavy_job_waits_for_light_runs_that_outlive_the_job_they_started_beside(self):
        first, light = self.heavy_job(), self.light_job()
        self.finish(first)
        third = self.start('third', self.three)
        self.waiting(third, 'waiting on lock;')
        self.assertFalse(third[1].exists())
        self.refused(WAITING, name='later')
        self.finish(light)
        self.running(third, 'heavy.lock')
        self.finish(third)

    def test_a_waiter_behind_its_own_repositorys_job_lets_light_runs_start_until_that_job_ends(self):
        first = self.heavy_job()
        shard = self.start('shard', self.one)
        self.waiting(shard, 'second heavy job must be from a different repository')
        light = self.light_job()
        with mock.patch.object(heavy, 'process_age', return_value=120):
            self.assertIn('heavy job waiting: yes\n', self.run_cli('status')[1])
        self.finish(first)
        self.refused(WAITING, name='later')  # the shard now waits for the light run alone
        self.assertFalse(shard[1].exists())
        self.finish(light)
        self.running(shard, 'heavy.lock')
        self.finish(shard)

    def test_another_waiter_or_an_unknown_one_still_stops_light_runs(self):
        first = self.heavy_job()
        shard = self.start('shard', self.one)
        self.waiting(shard, 'second heavy job must be from a different repository')
        third = self.start('third', self.three, free=11)
        self.waiting(third, 'needs 12.0 GB free memory')
        self.refused(WAITING, name='third-waits')
        third[0].kill()
        third[0].wait()
        intent = os.open(self.root / 'heavy-intent.lock', os.O_RDWR)
        self.addCleanup(os.close, intent)
        for index in range(heavy.MARK_RECORDS):  # an older version's waiter names no repository
            os.pwrite(intent, b'\0' * heavy.REPO_LEN, heavy.MARK_LEN * heavy.MARK_RECORDS + index * heavy.REPO_LEN)
        with mock.patch.object(heavy, 'mark_repository'):
            self.assertTrue(heavy.mark_pending(intent, heavy.time.monotonic() + 60))
        self.refused(WAITING, name='unknown-waits')
        shard[0].kill()
        shard[0].wait()
        self.finish(first)

    # Rule 6

    def test_a_light_run_of_another_repository_starts_beside_a_light_command_that_asks_for_long(self):
        long = self.start('long', self.one, light=True, limit=('--max-minutes', '80'))
        self.running(long, 'heavy.lock')
        self.assertIn('asks for 80 minutes, above the 15 minute limit', long[3].read_text())
        light = self.light_job(limit=('--max-minutes', '15'))
        self.assertFalse(self.exclusive('heavy-2.lock'))
        self.finish(light)
        self.finish(long)

    # A crash, and an older version

    def test_a_light_wrapper_killed_beside_a_heavy_job_leaves_nothing_that_blocks_a_later_run(self):
        kill = 'os.kill(os.getpid(), signal.SIGKILL)'
        stages = {'before-launch': 'h.inherited_locks = lambda *a: %s\n' % kill,
                  'before-record': 'h.record = lambda *a: %s\n' % kill, 'running': ''}
        for stage, setup in stages.items():
            with self.subTest(stage=stage):
                first = self.heavy_job(stage)
                ready, release = self.root / (stage + '-group'), self.root / (stage + '-end')
                self.addCleanup(release.touch)
                command = ('import os, time\nfrom pathlib import Path\nPath(%r).write_text(str(os.getpid()))\n'
                           'while not Path(%r).exists(): time.sleep(0.01)\n' % (str(ready), str(release)))
                light = self.start(stage + '-light', self.two, light=True, command=command,
                                   setup='import os, signal\n' + setup)
                if stage == 'running':
                    self.wait_for(lambda: b'"child"' in (self.root / 'light-1.lock').read_bytes(), light[3].read_text)
                    light[0].kill()
                self.assertEqual(light[0].wait(timeout=20), -signal.SIGKILL, light[3].read_text())
                third = self.start(stage + '-third', self.three)
                if stage != 'before-launch':
                    self.waiting(third, 'waiting on lock;')  # the command still runs and holds its locks
                    self.wait_for(lambda: ready.exists() and ready.read_text(), 'the command did not start')
                    self.addCleanup(self.end_group, int(ready.read_text()))
                    release.touch()
                self.running(third, 'heavy-2.lock')
                self.finish(third)
                self.finish(self.light_job(stage + '-next'))
                self.finish(first)
                alone = self.heavy_job(stage + '-alone', self.three)
                self.finish(alone)

    def test_an_older_version_sees_a_held_slot_from_admission_until_the_light_run_ends(self):
        # An older version takes heavy.lock once the first job ends and then reads the slot records alone: a nonempty
        # record that it cannot decode, or one that names a live group, keeps it waiting.
        first = self.heavy_job()
        hold, reached, proceed = self.hold_at('h.inherited_locks', 'launch')
        light = self.start('light', self.two, light=True, setup=hold)
        self.wait_for(reached.exists, lambda: light[3].read_text())
        self.finish(first)
        slot = self.root / 'light-1.lock'
        self.assertTrue(self.exclusive('heavy.lock'))
        raw = slot.read_bytes()
        self.assertTrue(raw)
        self.assertIsNone(heavy.parse_record(raw))
        self.assertIsNone(heavy.PARTIAL_CHILD.search(raw))
        proceed.touch()
        self.running(light, 'light-1.lock')
        self.assertTrue(heavy.group_alive(json.loads(slot.read_text())['child']))
        self.finish(light)
        self.assertEqual(slot.read_bytes(), b'')

    # Batches

    def batch(self, name, *modules, setup=''):
        for module in modules:
            (self.two / (module + '.py')).write_text(
                'import time, unittest\nfrom pathlib import Path\nROOT = Path(%r)\nclass T(unittest.TestCase):\n'
                '    def test_a(self):\n        (ROOT / "%s.ready").touch()\n'
                '        while not (ROOT / "%s.release").exists(): time.sleep(0.01)\n' % (str(self.root), module, module))
            self.addCleanup((self.root / (module + '.release')).touch)
        stderr = self.root / (name + '.stderr')
        with stderr.open('w') as stream:
            wrapper = self.spawn('run', '--label', name, '--wait-seconds', '25', '--batch', '--jobs', '1', '--',
                                 sys.executable, '-m', 'unittest', *modules, cwd=self.two, wait_held=False, light=True,
                                 stderr=stream, setup='h.read_free_gb = lambda: 16; h.process_age = lambda pid: 120; ' + setup)
        return wrapper, stderr

    def reach(self, module, stderr):
        self.wait_for((self.root / (module + '.ready')).exists, lambda: module + ': ' + stderr.read_text())

    def test_a_batch_keeps_its_place_for_a_shard_and_yields_to_another_heavy_job(self):
        first = self.heavy_job()
        shard = self.start('shard', self.one, wait=60)
        self.waiting(shard, 'second heavy job must be from a different repository')
        marks = self.root / 'yields'
        setup = ('from pathlib import Path\nyielded = h.batch_readmit\ndef readmit(*a, **k):\n'
                 '    Path(%r).touch()\n    return yielded(*a, **k)\nh.batch_readmit = readmit\n' % str(marks))
        wrapper, stderr = self.batch('batch', 'beside_a', 'beside_b', 'beside_c', setup=setup)
        self.reach('beside_a', stderr)
        self.assertFalse(self.exclusive('heavy-2.lock'))
        (self.root / 'beside_a.release').touch()
        self.reach('beside_b', stderr)
        self.assertFalse(marks.exists())
        third = self.start('third', self.three)
        self.waiting(third, 'waiting on lock;')
        (self.root / 'beside_b.release').touch()
        self.running(third, 'heavy-2.lock')
        self.assertTrue(marks.exists())
        self.assertFalse((self.root / 'beside_c.ready').exists())
        self.finish(third)
        self.reach('beside_c', stderr)  # it queues again and starts beside the first job once more
        self.assertFalse(self.exclusive('heavy-2.lock'))
        (self.root / 'beside_c.release').touch()
        self.assertEqual(wrapper.wait(timeout=20), 0, stderr.read_text())
        self.assertEqual((self.root / 'light-1.lock').read_bytes(), b'')
        self.finish(first)
        self.running(shard, 'heavy.lock')
        self.finish(shard)

    def test_a_batch_beside_the_job_left_keeps_its_place_for_a_shard_until_that_job_ends(self):
        left = self.left_job()
        shard = self.start('shard', self.three, wait=60)
        self.waiting(shard, 'second heavy job must be from a different repository')
        wrapper, stderr = self.batch('batch', 'left_a', 'left_b', 'left_c')
        self.reach('left_a', stderr)
        (self.root / 'left_a.release').touch()
        self.reach('left_b', stderr)
        self.assertFalse(shard[1].exists())
        self.finish(left)
        (self.root / 'left_b.release').touch()
        self.running(shard, 'heavy.lock')
        self.assertFalse((self.root / 'left_c.ready').exists())
        self.finish(shard)
        self.reach('left_c', stderr)
        (self.root / 'left_c.release').touch()
        self.assertEqual(wrapper.wait(timeout=20), 0, stderr.read_text())

    def test_a_batch_beside_a_heavy_job_shows_a_held_slot_between_modules(self):
        first = self.heavy_job()
        hold, reached, proceed = self.hold_at('h.batch_wait', 'between')
        wrapper, stderr = self.batch('batch', 'gap_a', 'gap_b', setup=hold)
        self.reach('gap_a', stderr)
        (self.root / 'gap_a.release').touch()
        self.wait_for(reached.exists, stderr.read_text)
        self.assertEqual((self.root / 'light-1.lock').read_bytes(), heavy.STARTING)
        proceed.touch()
        self.reach('gap_b', stderr)
        (self.root / 'gap_b.release').touch()
        self.assertEqual(wrapper.wait(timeout=20), 0, stderr.read_text())
        self.assertEqual((self.root / 'light-1.lock').read_bytes(), b'')
        self.finish(first)

    # Reports

    def test_status_and_pause_show_light_runs_beside_a_heavy_job(self):
        first, light = self.heavy_job(), self.light_job('beta')
        with mock.patch.object(heavy, 'process_age', return_value=120), mock.patch.object(heavy, 'waiting_count', lambda: 2):
            for ended in (False, True):
                with self.subTest(first_ended=ended):
                    text = self.run_cli('status')[1]
                    lines, blocked, unknown = pause.heavy_facts()
                    self.assertIn(SHARED + '\n', text)
                    self.assertIn('light slot 1:\n  label: beta\n', text)
                    self.assertIn('heavy job waiting: no\n', text)
                    self.assertIn(SHARED, lines)
                    self.assertIn('light slots in use: 1', lines)
                    self.assertIn('1 light run is still running', blocked)
                    self.assertEqual(unknown, [])
                    if not ended:
                        self.assertIn('heavy lock: held\n  label: first\n', text)
                        self.assertIn('waiting: about 0', lines)
                        self.finish(first)
            self.finish(light)
            self.assertIn('second heavy lock: free', pause.heavy_facts()[0])
        self.assertIn('second heavy lock: free\n', self.run_cli('status')[1])

    def test_status_and_pause_show_light_runs_beside_the_job_left(self):
        left, light = self.left_job(), self.light_job('beta')
        with mock.patch.object(heavy, 'process_age', return_value=120), mock.patch.object(heavy, 'waiting_count', lambda: 2):
            text = self.run_cli('status')[1]
            lines, blocked, unknown = pause.heavy_facts()
            self.assertIn(MAIN_SHARED + '\nsecond heavy lock: held\n  label: left\n', text)
            self.assertIn('light slot 1:\n  label: beta\n', text)
            self.assertIn('heavy job waiting: no\nwaiting: about 0\n', text)
            self.assertIn(MAIN_SHARED, lines)
            self.assertIn('waiting: about 0', lines)
            self.assertIn('a heavy job holds the second heavy lock', blocked)
            self.assertIn('1 light run is still running', blocked)
            self.assertEqual(unknown, [])
            self.finish(left)
            self.assertIn('heavy lock: free\nsecond heavy lock: free\n', self.run_cli('status')[1])
            self.finish(light)


del SlotProcesses  # its own cases run in tests.test_heavy_run
