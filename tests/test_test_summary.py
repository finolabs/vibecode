"""The failure summary, clusters, kept batch output and cached baseline (docs/specs/review-scope.md I4); synthetic output."""
import calendar
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills' / 'delegate' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import test_summary as ts

SEP = '=' * 70
DASH = '-' * 70


def block(kind, header, frames, exception):
    lines = [SEP, '%s: %s' % (kind, header), DASH, 'Traceback (most recent call last):']
    for path, line in frames:
        lines += ['  File "%s", line %d, in f' % (path, line), '    code()']
    lines.append(exception)
    return lines + ['']


def output(*blocks, ran=3, status='FAILED (failures=1, errors=1)'):
    lines = ['..F', 'some print output']
    for item in blocks:
        lines += item
    lines += [DASH, 'Ran %d tests in 0.010s' % ran, '', status, '']
    return '\n'.join(lines)


class ParseTest(unittest.TestCase):
    root = '/work/repo'

    def test_reads_id_exception_message_and_the_top_repository_frame(self):
        text = output(
            block('FAIL', 'test_a (tests.test_x.T.test_a)',
                  [('/work/repo/tests/test_x.py', 9), ('/usr/lib/python3/unittest/case.py', 700)],
                  'AssertionError: 3 != 4 : ' + 'x' * 300),
            block('ERROR', 'test_b (tests.test_x.T.test_b)',
                  [('/work/repo/tests/test_x.py', 12), ('/work/repo/lib/core.py', 40)], 'KeyError: \'name\''))
        found = ts.parse(text, self.root)
        self.assertEqual([f['id'] for f in found], ['tests.test_x.T.test_a', 'tests.test_x.T.test_b'])
        self.assertEqual(found[0]['exception'], 'AssertionError')
        self.assertEqual(len(found[0]['message']), 160)
        self.assertTrue(found[0]['message'].startswith('3 != 4 : xx'))
        self.assertEqual(found[0]['frame'], 'tests/test_x.py:9')
        self.assertEqual(found[1]['frame'], 'lib/core.py:40')
        self.assertEqual((found[1]['exception'], found[1]['message']), ('KeyError', "'name'"))

    def test_older_headers_import_failures_and_subtests(self):
        text = output(
            block('FAIL', 'test_a (tests.test_x.T)', [('/work/repo/tests/test_x.py', 3)], 'AssertionError'),
            block('ERROR', 'tests.test_gone (unittest.loader._FailedTest.tests.test_gone)',
                  [('/usr/lib/python3/unittest/loader.py', 10)], "ModuleNotFoundError: No module named 'tests.test_gone'"),
            block('FAIL', 'test_c (tests.test_x.T.test_c) [one] (n=1)', [('/work/repo/tests/test_x.py', 5)],
                  'AssertionError: one'))
        found = ts.parse(text, self.root)
        self.assertEqual([f['id'] for f in found], ['tests.test_x.T.test_a', 'tests.test_gone', 'tests.test_x.T.test_c'])
        self.assertEqual((found[0]['exception'], found[0]['message']), ('AssertionError', ''))
        self.assertIsNone(found[1]['frame'])

    def test_a_chained_exception_reports_the_last_one(self):
        lines = block('ERROR', 'test_a (m.T.test_a)', [('/work/repo/m.py', 2)], 'ValueError: first')
        lines[-1:] = ['', 'During handling of the above exception, another exception occurred:', '',
                      'Traceback (most recent call last):', '  File "/work/repo/m.py", line 4, in test_a',
                      '    raise RuntimeError("second")', '    ^^^^^^^^', 'RuntimeError: second', '']
        found = ts.parse(output(lines), self.root)
        self.assertEqual((found[0]['exception'], found[0]['message'], found[0]['frame']),
                         ('RuntimeError', 'second', 'm.py:4'))

    def test_control_characters_never_reach_the_summary(self):
        found = ts.parse(output(block('FAIL', 'test_a (m.T.test_a)', [('/work/repo/m.py', 1)],
                                      'AssertionError: a\x1b[31mred\x07')), self.root)
        self.assertEqual(found[0]['message'], 'a?[31mred?')

    def test_normalized_messages_replace_numbers_paths_and_hex_ids(self):
        self.assertEqual(ts.normalize("<Obj at 0x7f00aa> in /tmp/a/b.txt: 12 != 13, commit 3f9a2b1c4d"),
                         '<Obj at <hex>> in <path>: <n> != <n>, commit <hex>')


class ClusterTest(unittest.TestCase):
    def failure(self, test, frame, message, module='tests.m'):
        return {'id': test, 'exception': 'AssertionError', 'message': message, 'frame': frame, 'module': module}

    def test_same_frame_and_normalized_message_form_one_cluster(self):
        failures = [self.failure('tests.a.T.t1', 'lib/x.py:4', 'got 3 items', 'tests.a'),
                    self.failure('tests.b.T.t2', 'lib/x.py:4', 'got 7 items', 'tests.b'),
                    self.failure('tests.a.T.t3', 'lib/x.py:9', 'got 3 items', 'tests.a'),
                    self.failure('tests.a.T.t4', 'lib/x.py:4', 'other', 'tests.a')]
        groups = ts.clusters(failures)
        self.assertEqual([g['tests'] for g in groups], [['tests.a.T.t1', 'tests.b.T.t2'], ['tests.a.T.t3'],
                                                        ['tests.a.T.t4']])
        self.assertEqual(groups[0]['modules'], ['tests.a', 'tests.b'])
        self.assertEqual(groups[0]['message'], 'got <n> items')


class ModuleReportTest(unittest.TestCase):
    root = '/work/repo'

    def test_baseline_failures_are_split_out_and_a_complete_module_is_maskable(self):
        text = output(block('FAIL', 'test_a (m.T.test_a)', [('/work/repo/m.py', 1)], 'AssertionError: a'),
                      block('ERROR', 'test_b (m.T.test_b)', [('/work/repo/m.py', 2)], 'KeyError: b'))
        report = ts.module_report('m', 1, 'failed', text.encode(), self.root, {'m.T.test_a', 'm.T.test_b'})
        self.assertEqual((report['failed_ids'], report['known_ids'], report['complete']),
                         ([], ['m.T.test_a', 'm.T.test_b'], True))
        self.assertTrue(ts.only_known([report]))
        report = ts.module_report('m', 1, 'failed', text.encode(), self.root, {'m.T.test_a'})
        self.assertEqual((report['failed_ids'], report['known_ids']), (['m.T.test_b'], ['m.T.test_a']))
        self.assertFalse(ts.only_known([report]))

    def test_unparsed_failures_timeouts_and_not_run_never_count_as_known(self):
        truncated = output(block('FAIL', 'test_a (m.T.test_a)', [('/work/repo/m.py', 1)], 'AssertionError: a'),
                           status='FAILED (failures=2)')
        report = ts.module_report('m', 1, 'failed', truncated.encode(), self.root, {'m.T.test_a'})
        self.assertFalse(report['complete'])
        self.assertFalse(ts.only_known([report]))
        for result in ('timeout', 'stopped', 'not-run'):
            self.assertFalse(ts.only_known([ts.module_report('m', 124, result, b'', self.root, set())]))
        self.assertTrue(ts.only_known([ts.module_report('m', 0, 'passed', b'', self.root, set())]))

    def test_summary_lines_list_new_failures_clusters_and_baseline_ids_only(self):
        text = output(block('FAIL', 'test_a (m.T.test_a)', [('/work/repo/m.py', 1)], 'AssertionError: secret 42'),
                      block('ERROR', 'test_b (m.T.test_b)', [('/work/repo/m.py', 2)], 'KeyError: known detail'))
        reports = [ts.module_report('m', 1, 'failed', text.encode(), self.root, {'m.T.test_b'}),
                   ts.module_report('n', 124, 'timeout', b'', self.root, set())]
        lines = ts.summary_lines(reports)
        self.assertEqual(lines[0], 'new failures: 1 in 1 cluster; baseline failures: 1')
        self.assertIn('m.T.test_a AssertionError m.py:1 secret 42', lines)
        self.assertIn('n timeout: no failure details', lines)
        self.assertIn('cluster 1: 1 test at m.py:1: secret <n>', lines)
        self.assertIn('  rerun: m', lines)
        self.assertIn('baseline: m.T.test_b', lines)
        self.assertNotIn('known detail', '\n'.join(lines))
        self.assertNotIn('some print output', '\n'.join(lines))


class StoreBase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = account(self, Path(temporary.name) / 'home')
        self.data = self.home / '.finolabs' / 'vibecode'
        self.data.mkdir(parents=True, mode=0o700)
        patch = mock.patch.dict(os.environ, {'PATH': os.environ.get('PATH', '')}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def receipt(self, batch):
        return {'kind': 'test-batch', 'id': batch, 'head': None, 'checkout_id': None, 'clean_before': None,
                'clean_after': None, 'baseline': None, 'time': 1, 'modules': [
                    {'name': 'm', 'result': 'failed', 'exit': 1, 'ran': 1, 'failures': 1, 'errors': 0,
                     'failed_ids': ['m.T.test_a'], 'known_ids': [], 'complete': True}]}


class StoreTest(StoreBase):
    def test_a_batch_is_kept_privately_and_read_back(self):
        batch = ts.new_batch_id()
        ts.store_batch('abcd1234', batch, self.receipt(batch), {0: b'raw output'})
        folder = self.data / 'state' / 'test-batches' / 'abcd1234' / batch
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        for path in folder.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        receipt, outputs = ts.load_batch('abcd1234', batch)
        self.assertEqual(receipt['modules'][0]['failed_ids'], ['m.T.test_a'])
        self.assertEqual(outputs, {0: b'raw output'})
        self.assertNotIn('raw output', json.dumps(receipt))

    def test_bad_ids_are_refused(self):
        for bad in ('../x', '20261211T000000Z-zzzzzz', ''):
            with self.assertRaises(ValueError):
                ts.load_batch('abcd1234', bad)

    def test_keeps_only_batches_newer_than_14_days_among_the_20_newest(self):
        now = time.time()
        old = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now - 15 * 86400)) + '-000000'
        ts.store_batch('abcd1234', old, self.receipt(old), {}, now=now - 15 * 86400)
        made = []
        for index in range(22):
            batch = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now - 3600 + index)) + '-%06x' % index
            ts.store_batch('abcd1234', batch, self.receipt(batch), {0: b'x'}, now=now)
            made.append(batch)
        kept = sorted(p.name for p in (self.data / 'state' / 'test-batches' / 'abcd1234').iterdir())
        self.assertEqual(kept, made[-20:])
        other = ts.new_batch_id()
        ts.store_batch('ffff0000', other, self.receipt(other), {})
        self.assertEqual(len(list((self.data / 'state' / 'test-batches' / 'abcd1234').iterdir())), 20)

    def test_a_legacy_batch_with_an_invalid_date_orders_oldest_instead_of_failing(self):
        # Code review of PR 557, round 5: an id that matches the pattern with an impossible calendar date made `_order`
        # raise ValueError outside the read handler, aborting the lookup and the pruning of every other batch.
        now, head = time.time(), 'a' * 40
        good = ts.new_batch_id(now)
        ts.store_batch('abcd1234', good, dict(self.receipt(good), head=head, time_ns=int(now * 10 ** 9)), {}, now=now)
        folder = self.data / 'state' / 'test-batches' / 'abcd1234'
        for bad, receipt_head in (('20261399T250000Z-abcdef', 'b' * 40), ('20261332T000000Z-abcdef', head)):
            (folder / bad).mkdir(mode=0o700)
            (folder / bad / 'batch.json').write_text(json.dumps(dict(self.receipt(bad), head=receipt_head)))
            (folder / bad / 'batch.json').chmod(0o600)
        self.assertEqual(ts._order({}, '20261399T250000Z-abcdef'), (0, -1))
        self.assertEqual(ts.batch_at('abcd1234', head)['id'], good)
        later = ts.new_batch_id(now + 1)
        ts.store_batch('abcd1234', later, dict(self.receipt(later), time_ns=int(now * 10 ** 9) + 1), {}, now=now)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted({good, later}))  # pruned as expired

    def test_retention_keeps_exactly_20_and_prunes_a_legacy_receipt_before_a_timed_one(self):
        # Code round 2 deferrable of PR 557: at the cutoff, the batch that completed later in one second survives,
        # whatever its random suffix. Round 4 B1 (owner decision, 12/12/2026): a legacy receipt, with no `time_ns`,
        # orders older than every timed one, so it goes first and exactly 20 stay, the timed one of its second kept.
        now, head = time.time(), 'a' * 40
        second = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now - 3600))
        start = int(calendar.timegm(time.gmtime(now - 3600))) * 10 ** 9
        later, earlier = second + '-000000', second + '-ffffff'
        for name, at in ((earlier, start + 100), (later, start + 900)):
            ts.store_batch('abcd1234', name, dict(self.receipt(name), head=head, time_ns=at), {}, now=now)
        made = []
        for index in range(19):
            at = now - 1800 + index
            batch = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(at)) + '-%06x' % index
            ts.store_batch('abcd1234', batch, dict(self.receipt(batch), time_ns=int(at) * 10 ** 9), {}, now=now)
            made.append(batch)
        folder = self.data / 'state' / 'test-batches' / 'abcd1234'
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(made + [later]))
        legacy = second + '-777777'  # no `time_ns`: older than every timed receipt, whatever its second
        ts.store_batch('abcd1234', legacy, self.receipt(legacy), {}, now=now)
        kept = sorted(p.name for p in folder.iterdir())
        self.assertEqual(len(kept), ts.KEEP_COUNT)
        self.assertEqual(kept, sorted(made + [later]))
        self.assertEqual(ts.batch_at('abcd1234', head)['id'], later)


class BatchAtHeadTest(StoreBase):
    """The merge check reads the newest kept batch whose head is the pull request head (review-scope.md I4.4)."""

    def test_the_newest_batch_at_the_head_is_returned_and_other_heads_are_ignored(self):
        head, other = 'a' * 40, 'b' * 40
        now = time.time()
        for index, at in enumerate((head, head, other)):
            batch = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now - 60 + index)) + '-%06x' % index
            ts.store_batch('abcd1234', batch, dict(self.receipt(batch), head=at), {}, now=now)
        found = ts.batch_at('abcd1234', head)
        self.assertEqual(found['head'], head)
        self.assertTrue(found['id'].endswith('-000001'))
        self.assertIsNone(ts.batch_at('abcd1234', 'c' * 40))
        self.assertIsNone(ts.batch_at('ffff0000', head))

    def test_an_overfull_store_raises_before_any_receipt_is_read(self):
        # Code round 5 B1 of PR 557: a store left with more than 2 * KEEP_COUNT batches (interrupted pruning) opens no
        # receipt; the lookup raises so the merge check asks for a fresh run instead of reading the whole store.
        head, now = 'a' * 40, time.time()
        first = ts.new_batch_id()
        ts.store_batch('abcd1234', first, dict(self.receipt(first), head=head), {}, now=now)
        folder = self.data / 'state' / 'test-batches' / 'abcd1234'
        for index in range(2 * ts.KEEP_COUNT):
            name = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now - 7200 + index)) + '-%06x' % index
            (folder / name).mkdir(mode=0o700)
        opened = mock.Mock(wraps=ts.data_root.data_folder)
        with mock.patch.object(ts.data_root, 'data_folder', opened):
            with self.assertRaises(ts.StoreOverflow):
                ts.batch_at('abcd1234', head)
        self.assertEqual([call.args[0] for call in opened.call_args_list], ['state/test-batches/abcd1234'])
        (folder / name).rmdir()
        self.assertEqual(ts.batch_at('abcd1234', head)['id'], first)

    def test_within_one_second_the_later_completion_wins_and_a_tie_decides_nothing(self):
        # Code review B6 of PR 557: the random suffix never orders two batches of one second.
        head, now = 'a' * 40, time.time()
        second = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now - 60))
        start = int(calendar.timegm(time.gmtime(now - 60))) * 10 ** 9
        newer, older = second + '-000000', second + '-ffffff'
        for name, at, result in ((newer, start + 900, 'stopped'), (older, start + 100, 'passed')):
            receipt = dict(self.receipt(name), head=head, time_ns=at)
            receipt['modules'] = [dict(receipt['modules'][0], result=result)]
            ts.store_batch('abcd1234', name, receipt, {}, now=now)
        self.assertEqual(ts.batch_at('abcd1234', head)['id'], newer)
        legacy = second + '-777777'  # no `time_ns`: older than every timed receipt, so it never decides over one
        ts.store_batch('abcd1234', legacy, dict(self.receipt(legacy), head=head), {}, now=now)
        self.assertEqual(ts.batch_at('abcd1234', head)['id'], newer)
        other = 'c' * 40  # two legacy receipts in one second at one head are a genuine tie: no receipt decides
        for name in (second + '-111111', second + '-222222'):
            ts.store_batch('abcd1234', name, dict(self.receipt(name), head=other), {}, now=now)
        with self.assertRaises(ts.BatchTie):
            ts.batch_at('abcd1234', other)
        tied = 'd' * 40  # so are two timed receipts with equal `time_ns`
        for name in (second + '-333333', second + '-444444'):
            ts.store_batch('abcd1234', name, dict(self.receipt(name), head=tied, time_ns=start + 500), {}, now=now)
        with self.assertRaises(ts.BatchTie):
            ts.batch_at('abcd1234', tied)

    def test_a_timed_release_receipt_at_the_cutoff_survives_an_overlapping_legacy_receipt(self):
        # Code and security round 4 B1 of PR 557: the only receipt of a release head, the oldest of the 20 kept, is
        # never deleted because a legacy receipt of another head shares its second.
        release, now = 'a' * 40, time.time()
        second = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now - 3600))
        start = int(calendar.timegm(time.gmtime(now - 3600))) * 10 ** 9
        kept = second + '-ffffff'
        ts.store_batch('abcd1234', kept, dict(self.receipt(kept), head=release, time_ns=start + 500), {}, now=now)
        for index in range(19):
            at = now - 1800 + index
            batch = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(at)) + '-%06x' % index
            ts.store_batch('abcd1234', batch, dict(self.receipt(batch), head='b' * 40, time_ns=int(at) * 10 ** 9),
                           {}, now=now)
        legacy = second + '-000000'
        ts.store_batch('abcd1234', legacy, dict(self.receipt(legacy), head='c' * 40), {}, now=now)
        names = sorted(p.name for p in (self.data / 'state' / 'test-batches' / 'abcd1234').iterdir())
        self.assertEqual(len(names), ts.KEEP_COUNT)
        self.assertIn(kept, names)
        self.assertNotIn(legacy, names)
        self.assertEqual(ts.batch_at('abcd1234', release)['id'], kept)

    def test_every_kept_batch_is_read_not_the_first_20_ids(self):
        # Code and security round 3 B1 of PR 557: the receipt that completed last decides even when its id sorts
        # outside the 20 newest names (more batches than retention keeps, as a concurrent writer can leave).
        head, now = 'a' * 40, time.time()
        with mock.patch.object(ts, 'prune'):
            names = []
            for index in range(25):
                at = now - 600 + index
                batch = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(at)) + '-%06x' % index
                receipt = dict(self.receipt(batch), head='b' * 40, time_ns=int(at) * 10 ** 9)
                if index == 0:  # oldest id, latest completion
                    receipt.update(head=head, time_ns=int(now) * 10 ** 9)
                elif index == 24:  # newest id, at the head, completed earlier
                    receipt['head'] = head
                ts.store_batch('abcd1234', batch, receipt, {}, now=now)
                names.append(batch)
        self.assertNotIn(names[0], sorted(names, reverse=True)[:ts.KEEP_COUNT])
        self.assertEqual(ts.batch_at('abcd1234', head)['id'], names[0])

    def test_a_bad_code_or_head_is_refused(self):
        for code, head in (('../x', 'a' * 40), ('abcd1234', 'HEAD')):
            with self.assertRaises(ValueError):
                ts.batch_at(code, head)


class BaselineCacheTest(StoreBase):
    commit = 'a' * 40

    def test_records_ids_per_module_and_merges_later_modules(self):
        self.assertEqual(ts.load_baseline('abcd1234', self.commit), {})
        ts.save_baseline('abcd1234', self.commit, {'m': ['m.T.test_a']})
        ts.save_baseline('abcd1234', self.commit, {'n': []})
        self.assertEqual(ts.load_baseline('abcd1234', self.commit), {'m': ['m.T.test_a'], 'n': []})
        path = self.data / 'state' / 'test-baselines' / 'abcd1234' / (self.commit + '.json')
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(set(json.loads(path.read_text())), {'commit', 'env', 'modules', 'time'})

    def test_a_bad_commit_or_unreadable_cache_reads_as_empty(self):
        with self.assertRaises(ValueError):
            ts.save_baseline('abcd1234', 'HEAD', {})
        folder = self.data / 'state' / 'test-baselines' / 'abcd1234'
        folder.mkdir(parents=True, mode=0o700)
        (folder / (self.commit + '.json')).write_text('not json')
        self.assertEqual(ts.load_baseline('abcd1234', self.commit), {})

    def baseline_repo(self):
        repo = self.home / 'repo'
        repo.mkdir()
        ts._git(repo, 'init', '-q')
        ts._git(repo, '-c', 'user.name=Synthetic', '-c', 'user.email=noreply@example.com',
                '-c', 'commit.gpgsign=false', 'commit', '-q', '--allow-empty', '-m', 'one')
        return repo, ts._git(repo, 'rev-parse', 'HEAD')

    def test_the_baseline_worktree_lives_under_private_state_and_is_removed(self):
        repo, commit = self.baseline_repo()
        path = ts.add_baseline_worktree(str(repo), 'abcd1234', commit)
        self.assertTrue(str(path).startswith(str(self.data / 'state' / 'test-baselines' / 'abcd1234')))
        self.assertTrue(path.is_dir())
        ts.remove_baseline_worktree(str(repo), path)
        self.assertFalse(path.exists())
        listed = ts._git(repo, 'worktree', 'list')
        self.assertEqual(len(listed.splitlines()), 1)
        self.assertEqual(sorted(p.name for p in (self.data / 'state' / 'test-baselines' / 'abcd1234').iterdir()), [])

    def test_add_sweeps_only_stale_baseline_worktrees_for_this_code(self):
        repo, commit = self.baseline_repo()
        stale = ts.add_baseline_worktree(repo, 'abcd1234', commit)
        young = ts.add_baseline_worktree(repo, 'abcd1234', commit)
        cutoff = ts.add_baseline_worktree(repo, 'abcd1234', commit)
        other_code = ts.add_baseline_worktree(repo, 'abcd5678', commit)
        other_name = stale.with_name('other')
        ts._git(repo, 'worktree', 'add', '--quiet', '--detach', str(other_name), commit)
        orphan = stale.with_name('work-orphan')
        orphan.mkdir()
        link = stale.with_name('work-link')
        link.symlink_to(other_name, target_is_directory=True)
        now = time.time()
        for path in (stale, other_code, other_name, orphan, link):
            os.utime(path, (now - 86401,) * 2, follow_symlinks=False)
        os.utime(cutoff, (now - 86400,) * 2)
        with mock.patch.object(ts.time, 'time', return_value=cutoff.stat().st_mtime + 86400):
            new = ts.add_baseline_worktree(repo, 'abcd1234', commit)
        listed = ts._git(repo, 'worktree', 'list', '--porcelain').splitlines()
        for path in (stale, orphan):
            self.assertFalse(path.exists())
            self.assertNotIn(f'worktree {path}', listed)
        for path in (young, cutoff, other_code, other_name, new):
            self.assertTrue(path.is_dir())
            self.assertIn(f'worktree {path}', listed)
        self.assertTrue(link.is_symlink())


class CommandTest(StoreBase):
    def run_cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, '-I', str(SCRIPTS / 'test_summary.py'), *args], capture_output=True,
                              text=True, cwd=cwd, env={'PATH': os.environ['PATH'], 'HOME': str(self.home)})

    def large_summary(self, count, *args):
        import contextlib
        import io

        failures = [dict(id=f"tests.test_example.Demo.test_{i:03d}", module="tests.test_example",
                         frame=f"fixture.py:{i}", exception="AssertionError",
                         message="synthetic fixture check failed " + "café " * 12)
                    for i in range(count)]
        report = dict(name="tests.test_example", result="failed", complete=True, failures=failures,
                      failed_ids=[failure["id"] for failure in failures], known_ids=[])
        out = io.StringIO()
        with mock.patch.multiple(ts, checkout_code=lambda *_: "demo", _git=lambda *_: "/synthetic",
                                 summarize=lambda *_: [report]), contextlib.redirect_stdout(out):
            code = ts.main(["20261101T000000Z-abcdef", *args])
        return code, out.getvalue()

    def test_large_summary_omits_duplicate_cluster_detail(self):
        code, short = self.large_summary(24)
        self.assertLessEqual(len(short.encode()), 4096)
        full_code, full = self.large_summary(24, "--full")
        self.assertEqual(code, full_code)
        self.assertGreater(len(full.encode()), 4096)
        self.assertTrue(short.startswith("new failures: 24 "))
        self.assertTrue(short.rstrip().endswith("use --full."))

    def test_large_summary_keeps_all_failure_lines_even_over_budget(self):
        code, short = self.large_summary(80)
        full_code, full = self.large_summary(80, "--full")
        self.assertEqual(code, full_code)
        self.assertGreater(len(short.encode()), 4096)
        failures = [line for line in full.splitlines() if line.startswith("tests.test_example.Demo.")]
        self.assertEqual(len(failures), 80)
        self.assertTrue(all(line in short.splitlines() for line in failures))

    def test_prints_the_summary_of_a_kept_batch_in_this_checkout(self):
        repo = self.home / 'repo'
        (repo / '.git').mkdir(parents=True)
        code = ts.checkout_code(str(repo))
        batch = ts.new_batch_id()
        text = output(block('FAIL', 'test_a (m.T.test_a)', [(str(repo.resolve() / 'm.py'), 3)], 'AssertionError: a 1'),
                      status='FAILED (failures=1)')
        receipt = self.receipt(batch)
        ts.store_batch(code, batch, receipt, {0: text.encode()})
        done = self.run_cli(batch, cwd=repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('m.T.test_a AssertionError m.py:3 a 1', done.stdout)
        self.assertNotIn('some print output', done.stdout)
        missing = self.run_cli(ts.new_batch_id(), cwd=repo)
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(self.run_cli('../etc', cwd=repo).returncode, 2)


    def test_replay_reads_the_kept_stderr_evidence_not_the_combined_output(self):
        # code review of PR 557, round 2: the live batch reads failures from stderr alone; a replay from the combined
        # output let stdout noise (here an inner unittest report a test printed) replace the real failure.
        repo = self.home / 'repo'
        (repo / '.git').mkdir(parents=True)
        code = ts.checkout_code(str(repo))
        batch = ts.new_batch_id()
        real = output(block('FAIL', 'test_a (m.T.test_a)', [(str(repo.resolve() / 'm.py'), 3)], 'AssertionError: a 1'),
                      status='FAILED (failures=1)')
        noise = output(block('ERROR', 'test_inner (inner.T.test_inner)', [(str(repo.resolve() / 'inner.py'), 9)],
                             'RuntimeError: inner'), status='FAILED (errors=1)')
        ts.store_batch(code, batch, self.receipt(batch), {0: (noise + real).encode()}, evidence={0: real.encode()})
        folder = self.data / 'state' / 'test-batches' / code / batch
        self.assertEqual(stat.S_IMODE((folder / '0.err').stat().st_mode), 0o600)
        done = self.run_cli(batch, cwd=repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('m.T.test_a AssertionError m.py:3 a 1', done.stdout)
        self.assertNotIn('test_inner', done.stdout)
        # A batch kept before the evidence file existed still replays from its combined output.
        legacy = ts.new_batch_id()
        ts.store_batch(code, legacy, self.receipt(legacy), {0: real.encode()})
        self.assertIn('m.T.test_a AssertionError m.py:3 a 1', self.run_cli(legacy, cwd=repo).stdout)


if __name__ == '__main__':
    unittest.main()
