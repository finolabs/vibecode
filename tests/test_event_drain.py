"""Shadow verdicts from a synthetic ledger and the real local log scanner."""
import fcntl
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/delegate/scripts'))
import event_drain

DISPATCH = 'd20261210-091500-abcd'
TS = '2026-12-10T09:15:00+00:00'
HEAD = 'a' * 40


class EventDrainTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        home = account(self, base / 'home')
        env = mock.patch.dict(os.environ, {'HOME': str(home), 'LANG': 'C'}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        root = home / '.finolabs/vibecode'
        root.mkdir(parents=True, mode=0o700)
        self.ledger = root / 'ledger.jsonl'
        self.shadow = root / 'state' / event_drain.NAME
        logs = base / '.finolabs/logs'
        logs.mkdir(parents=True, mode=0o700)
        # A linked worktree's own folder, then the main checkout's (`log_scan.run_log_folders`).
        self.main_logs = base / 'main/.finolabs/logs'
        self.log = logs / (DISPATCH + '-synthetic.json')
        folder_patch = mock.patch.object(event_drain.log_scan, 'run_log_folders', return_value=[logs, self.main_logs])
        folder_patch.start()
        self.addCleanup(folder_patch.stop)
        self.start = dict(event='start', id=DISPATCH, ts=TS, project='sample', task='synthetic task',
                          kind='implement', grade='easy', agent='codex', model='synthetic-model', reason='routing',
                          checkout_id='b' * 64)
        self.ended = dict(event='ended', id=DISPATCH, ts=TS, exit=0)

    def write_ledger(self, *rows):
        self.ledger.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
        self.ledger.chmod(0o600)

    def rows(self):
        return [json.loads(line) for line in self.shadow.read_bytes().splitlines()]

    def test_writes_only_shadow_fields_once_and_does_not_write_the_ledger(self):
        self.write_ledger(dict(self.start, head=HEAD), self.ended)
        self.log.write_text('synthetic runner output\n', encoding='utf-8')
        before = self.ledger.read_bytes()
        with mock.patch.object(event_drain.ledger, 'now', return_value=TS):
            event_drain.drain(DISPATCH)
        written = self.shadow.read_bytes()
        event_drain.drain(DISPATCH)
        self.assertEqual(self.rows(), [dict(ts=TS, id=DISPATCH, head=HEAD, verdict='record', reason='run-done')])
        self.assertEqual(stat.S_IMODE(self.shadow.stat().st_mode), 0o600)
        self.assertEqual(self.shadow.read_bytes(), written)
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_clean_review_routes_with_only_a_dispatch_bound_head(self):
        session_bind = dict(event='bind', ts=TS, head='c' * 40, agent='codex',
                            checkout_id=self.start['checkout_id'])
        review = dict(self.start, kind='review')
        self.log = self.log.with_suffix('.log')
        self.log.write_text('synthetic review output\n', encoding='utf-8')
        finished = dict(event='finish', id=DISPATCH, ts=TS, outcome='accepted', rework_rounds=0, reviewed_head=HEAD)
        for binding, head in [((), 'unknown'), ((dict(session_bind, id=DISPATCH, head=HEAD),), HEAD),
                              ((finished,), HEAD)]:
            with self.subTest(head=head):
                self.shadow.unlink(missing_ok=True)
                self.write_ledger(review, session_bind, self.ended, *binding)
                event_drain.drain(DISPATCH)
                row, = self.rows()
                self.assertEqual((row['head'], row['verdict'], row['reason']), (head, 'route', 'review-done'))

    def test_scanner_findings_escalate_without_copying_the_log(self):
        self.write_ledger(self.start, self.ended)
        marker = '-----' + 'BEGIN PRIVATE KEY-----'
        self.log.write_text(marker + '\nsynthetic fixture\n-----END PRIVATE' + ' KEY-----\n', encoding='utf-8')
        event_drain.drain(DISPATCH)
        row, = self.rows()
        self.assertEqual((row['verdict'], row['reason']), ('escalate', 'scan'))
        self.assertNotIn(b'synthetic fixture', self.shadow.read_bytes())

    def test_missing_or_unreadable_evidence_and_an_empty_log_escalate(self):
        cases = [
            ('missing start', (self.ended,), b'normal\n'),
            ('missing ended', (self.start,), b'normal\n'),
            ('missing log', (self.start, self.ended), None),
            ('unreadable log', (self.start, self.ended), b'\0'),
            ('empty log', (self.start, self.ended), b''),
        ]
        for label, ledger, log in cases:
            with self.subTest(label=label):
                self.shadow.unlink(missing_ok=True)
                self.log.unlink(missing_ok=True)
                self.write_ledger(*ledger)
                if log is not None:
                    self.log.write_bytes(log)
                event_drain.drain(DISPATCH)
                row, = self.rows()
                self.assertEqual((row['verdict'], row['reason']), ('escalate', 'missing-evidence'))

    def test_exit_failure_precedes_missing_evidence(self):
        for code in (2, -15, 'hard_cap', 'load_guard'):
            with self.subTest(code=code):
                self.shadow.unlink(missing_ok=True)
                self.write_ledger(dict(self.ended, exit=code))  # Neither the start nor the log exists.
                with mock.patch.object(event_drain.log_scan, 'scan') as scan:
                    event_drain.drain(DISPATCH)
                scan.assert_not_called()
                row, = self.rows()
                self.assertEqual((row['verdict'], row['reason']), ('escalate', 'failed'))

    def test_drops_only_the_oldest_row_at_the_limit(self):
        self.shadow.parent.mkdir(mode=0o700)
        old = [dict(ts=TS, id=f'd20261209-091500-{n:04x}', head='unknown', verdict='record', reason='run-done')
               for n in range(2000)]
        self.shadow.write_text(''.join(json.dumps(row) + '\n' for row in old), encoding='utf-8')
        self.shadow.chmod(0o600)
        self.write_ledger(self.start, self.ended)
        event_drain.drain(DISPATCH)
        rows = self.rows()
        self.assertEqual(len(rows), 2000)
        self.assertEqual(rows[:-1], old[1:])
        self.assertEqual(rows[-1]['id'], DISPATCH)

    def test_refuses_a_shadow_symlink_without_touching_its_target(self):
        self.write_ledger(self.start, self.ended)
        before = self.ledger.read_bytes()
        self.shadow.parent.mkdir(mode=0o700)
        self.shadow.symlink_to(self.ledger)
        event_drain.drain(DISPATCH)
        self.assertTrue(self.shadow.is_symlink())
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_finds_the_log_in_the_main_checkout_and_under_a_bare_name(self):
        self.main_logs.mkdir(parents=True, mode=0o700)
        review = dict(self.start, kind='review')
        for log in (self.main_logs / (DISPATCH + '-synthetic.log'), self.log.with_name(DISPATCH + '.log'),
                    self.main_logs / (DISPATCH + '.log')):
            with self.subTest(log=log.relative_to(log.parents[2]).as_posix()):
                self.shadow.unlink(missing_ok=True)
                self.write_ledger(review, self.ended)
                log.write_text('synthetic review output\n', encoding='utf-8')
                event_drain.drain(DISPATCH)
                log.unlink()
                row, = self.rows()
                self.assertEqual((row['verdict'], row['reason']), ('route', 'review-done'))

    def test_ambiguous_logs_are_missing_evidence(self):
        self.main_logs.mkdir(parents=True, mode=0o700)
        self.write_ledger(self.start, self.ended)
        for pair in ((self.log, self.main_logs / self.log.name),
                     (self.log, self.log.with_name(DISPATCH + '.log'))):
            with self.subTest(names=[p.name for p in pair]):
                self.shadow.unlink(missing_ok=True)
                for log in pair:
                    log.write_text('synthetic runner output\n', encoding='utf-8')
                with mock.patch.object(event_drain.log_scan, 'scan_descriptor') as scan:
                    event_drain.drain(DISPATCH)
                scan.assert_not_called()
                for log in pair:
                    log.unlink()
                row, = self.rows()
                self.assertEqual((row['verdict'], row['reason']), ('escalate', 'missing-evidence'))

    def test_never_creates_a_missing_or_vanished_log_folder(self):
        self.write_ledger(self.start, self.ended)
        self.log.parent.rmdir()
        event_drain.drain(DISPATCH)
        self.assertFalse(self.log.parent.exists())
        self.assertFalse(self.main_logs.parent.exists())
        row, = self.rows()
        self.assertEqual((row['verdict'], row['reason']), ('escalate', 'missing-evidence'))
        # A folder removed between the listing and the scan stays removed and reads as unscanned.
        self.assertEqual(event_drain.scan_log(self.log.parent, self.log.name), 'not_scanned')
        self.assertFalse(self.log.parent.exists())

    def test_locks_only_its_own_lock_file_not_the_state_folder(self):
        self.write_ledger(self.start, self.ended)
        self.log.write_text('synthetic runner output\n', encoding='utf-8')
        self.shadow.parent.mkdir(mode=0o700)
        state = os.open(self.shadow.parent, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, state)
        fcntl.flock(state, fcntl.LOCK_EX)  # Another state writer holds the folder; the drain must not wait on it.
        event_drain.drain(DISPATCH)
        row, = self.rows()
        self.assertEqual(row['id'], DISPATCH)
        lock = self.shadow.with_name(event_drain.LOCK)
        self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o600)
        self.assertEqual(lock.read_bytes(), b'')

    def test_refuses_a_lock_symlink_without_touching_its_target(self):
        self.write_ledger(self.start, self.ended)
        before = self.ledger.read_bytes()
        self.shadow.parent.mkdir(mode=0o700)
        self.shadow.with_name(event_drain.LOCK).symlink_to(self.ledger)
        event_drain.drain(DISPATCH)
        self.assertFalse(self.shadow.exists())
        self.assertEqual(self.ledger.read_bytes(), before)
