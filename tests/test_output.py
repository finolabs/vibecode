"""Part F of output cutting, with a synthetic account and store."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

from tests.data_root_fixture import account

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import heavy_gate_hook
import output
import output_store


class OutputTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        home = account(self, self.base / 'home')
        self.store = home / '.finolabs/vibecode/state/output'
        self.store.mkdir(parents=True, mode=0o700)
        self.project = self.base / 'project'
        (self.project / '.git').mkdir(parents=True)
        old = Path.cwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, old)
        self.repository = output_store.project_digest(self.project)
        self.session = 'synthetic-session'
        self.digest = hashlib.sha256(self.session.encode()).hexdigest()[:16]
        self.folder = self.store / f'{self.repository}-{self.digest}'
        env = mock.patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def saved(self, text, name='1-log.txt', folder=None, mode=0o600):
        folder = self.folder if folder is None else folder
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / name
        path.write_text(text, encoding='utf-8')
        path.chmod(mode)
        return path

    def invoke(self, *args, data=b''):
        stdin = types.SimpleNamespace(buffer=io.BytesIO(data))
        stdout = types.SimpleNamespace(buffer=io.BytesIO())
        stderr = io.StringIO()
        with mock.patch.object(sys, 'stdin', stdin), mock.patch.object(sys, 'stdout', stdout), \
                contextlib.redirect_stderr(stderr):
            code = output.main(args)
        return code, stdout.buffer.getvalue().decode(), stderr.getvalue()

    def ok(self, *args, data=b''):
        code, text, error = self.invoke(*args, data=data)
        self.assertEqual((code, error), (0, ''))
        return text

    def test_show_modes_and_limit(self):
        data = 'zero\r\nCafé one\none last\n'.encode()
        self.assertEqual(self.ok('show', '--match', 'CAFÉ', data=data), '2: Café one\n')
        self.assertEqual(self.ok('show', '--count', data=data), '3\n')
        self.assertEqual(self.ok('show', '--count', '--match', 'one', data=data), '2\n')
        self.assertEqual(self.ok('show', '--lines', '1-2', data=data), 'zero\nCafé one\n')
        self.assertEqual(self.ok('show', '--json', 'rows.0.value', data=b'{"rows":[{"value":3}]}'), '3\n')
        for args, invalid in ((('--json', 'a.3'), b'{"a":[]}'), (('--json', 'a'), b'{'),
                              (('--lines', '2-1'), data)):
            with self.subTest(args=args):
                code, text, error = self.invoke('show', *args, data=invalid)
                self.assertEqual((code, text), (2, ''))
                self.assertTrue(error)
        self.assertEqual(self.ok('show', '--match', 'one', data=b'one\xff\n'), '1: one\ufffd\n')
        self.assertEqual(self.ok('show', '--json', 'a', data=b'{"a":"\xff"}'), '"\\ufffd"\n')
        data = ('é' * 60 + '\n').encode() * 80
        short = self.ok('show', '--match', 'é', data=data)
        full = self.ok('show', '--match', 'é', '--full', data=data)
        rows = short.splitlines()
        self.assertLessEqual(len(short.encode()), 4096)
        self.assertEqual(len(full.splitlines()), 80)
        self.assertEqual(rows[-1], f'{81 - len(rows)} item(s) omitted. Use --full.')

    def test_show_and_find_print_the_start_of_an_oversized_line(self):
        line = 'needle ' + 'é' * 3000
        self.saved(line)
        for result in (self.ok('show', '--lines', '1-1', data=line.encode()), self.ok('find', 'needle')):
            self.assertIn('needle ééé', result)
            self.assertLessEqual(len(result.encode()), 4096)
            self.assertRegex(result, r'\[\d+ bytes omitted\. Use --full\.\]')

    def test_find_and_list_include_codex_temporary_output(self):
        os.environ['TMPDIR'] = str(self.base)
        temporary = self.base / output_store.TEMP_PARENT / output_store.STORE
        temporary.parent.mkdir(mode=0o700)
        temporary.mkdir(mode=0o700)
        self.saved('temporary needle', '2-log.txt', folder=temporary / self.folder.name)
        self.saved('canonical needle')

        found = self.ok('find', 'needle', '--session', self.session)
        self.assertIn('temporary needle', found)
        self.assertIn('canonical needle', found)
        listed = self.ok('list', '--project')
        self.assertIn('  1  log', listed)
        self.assertIn('  2  log', listed)

    def test_find_with_fts_and_fallback(self):
        self.saved('ordinary line\nNEAR a needle "*" -\n')
        fts = self.ok('find', 'NEAR', 'needle')
        self.assertIn('/1-log.txt:2: NEAR a needle "*" -\n', fts)
        for word in ('"', '*', '-', 'NEAR "*" -'):
            with self.subTest(word=word):
                self.assertEqual(self.ok('find', word), fts)

        real_connect = sqlite3.connect

        class NoFTS(sqlite3.Connection):
            def execute(self, statement, *args):
                if statement.startswith('CREATE VIRTUAL TABLE'):
                    raise sqlite3.OperationalError('no such module: fts5')
                return super().execute(statement, *args)

        with mock.patch.object(output.sqlite3, 'connect', side_effect=lambda path: real_connect(path, factory=NoFTS)):
            for args in (('NEAR', 'needle'), ('"',), ('*',), ('-',)):
                with self.subTest(args=args):
                    self.assertEqual(self.ok('find', *args), fts)

    def test_scope_and_list(self):
        first = self.saved('match: selected\n')
        latest = self.saved('match: newest\n', '2-diff.txt', self.store / f'{self.repository}-{"1" * 16}')
        other = self.saved('match: different repository\n', folder=self.store / f'{"f" * 16}-{self.digest}')
        # Refuse any attempt to open another repository's record.
        other.chmod(0o644)
        os.utime(first.parent, (10, 10))
        os.utime(latest.parent, (20, 20))
        self.assertIn(f'Session: {"1" * 16}\n', self.ok('list'))
        self.assertRegex(self.ok('list'), r'2  diff  14 bytes  \d+s old')
        implicit = self.ok('find', 'match')
        self.assertIn('newest', implicit)
        explicit = self.ok('find', 'match', '--session', self.session)
        self.assertIn(f'Session: {self.digest}\n', explicit)
        self.assertIn('selected', explicit)
        self.assertNotIn('newest', explicit)
        project = self.ok('find', 'match', '--project')
        self.assertIn('newest', project)
        self.assertIn('selected', project)
        self.assertNotIn('different repository', project)
        bytes_in_row = lambda text: len(text.split('\n', 1)[1].encode())
        days = json.loads((self.store.parent / output_store.SAVINGS).read_bytes())
        self.assertEqual(next(iter(days.values())), {
            self.digest: [0, 2 * bytes_in_row(explicit), 0],
            '1' * 16: [0, 2 * bytes_in_row(implicit), 0],
        })

    def test_unsafe_entries_and_purge(self):
        safe = self.saved('needle\n')
        foreign = self.saved('needle\n', 'notes.txt')
        foreign_folder = self.store / 'notes'
        foreign_folder.mkdir()
        outside = self.base / 'unrelated.txt'
        outside.write_text('outside\n')
        linked = self.folder / '2-log.txt'
        linked.symlink_to(outside)
        wrong = self.saved('wrong mode\n', '3-log.txt', mode=0o644)
        twin = self.folder / '4-log.txt'
        twin.hardlink_to(outside)
        outside.chmod(0o600)
        for path in (linked, wrong, twin):
            with self.subTest(name=path.name):
                with mock.patch.object(output, 'scan', wraps=output.scan) as scan:
                    self.assertEqual(self.invoke('find', 'needle')[0], 2)
                    scan.assert_called_once_with('needle\n')
                self.assertEqual(self.invoke('list')[0], 2)
                self.assertEqual(self.invoke('purge')[0], 2)
                self.assertTrue(path.exists())
                path.unlink()
                safe = self.saved('needle\n')
        self.assertFalse(linked.exists())
        self.assertTrue(outside.exists())

        self.assertIn('needle', self.ok('find', 'needle'))
        self.assertNotIn('notes.txt', self.ok('list'))
        empty = self.saved('secondary\n', folder=self.store / f'{"e" * 16}-{self.digest}').parent
        self.ok('purge')
        self.assertFalse(safe.exists())
        self.assertFalse(empty.exists())
        self.assertTrue(foreign.exists())
        self.assertTrue(foreign_folder.exists())

    def test_unsafe_store_and_worker_store(self):
        moved = self.store.with_name('moved')
        self.store.rename(moved)
        self.store.symlink_to(moved, target_is_directory=True)
        self.assertEqual(self.invoke('list')[0], 2)
        self.assertEqual(self.invoke('purge')[0], 2)
        self.store.unlink()
        moved.rename(self.store)
        self.saved('global needle\n')
        run = self.base / ('fnl-run-' + '1' * 16)
        worker_store = run / 'output'
        run.mkdir(mode=0o700)
        worker_store.mkdir(mode=0o700)
        worker_folder = worker_store / self.folder.name
        self.saved('worker needle\n', folder=worker_folder)
        env = {'FNL_RUN_ROLE': 'worker', 'FNL_DISPATCH_ID': 'd20000101-000000-0000', 'TMPDIR': str(run)}
        with mock.patch.dict(os.environ, env, clear=True):
            text = self.ok('find', 'needle')
            self.assertIn('worker needle', text)
            self.assertNotIn('global needle', text)
            run.chmod(0o755)
            self.assertEqual(self.invoke('find', 'needle')[0], 2)
            run.chmod(0o700)
            self.ok('purge')
        self.assertFalse(worker_folder.exists())
        self.assertTrue(self.folder.exists())

    def test_find_removes_file_before_showing_any_text(self):
        private = self.saved('needle safe-looking line\n' + 'sk' + '-' + 'Z9' * 14 + '\n')
        safe = self.saved('needle visible [REDACTED]\n' * 200, '2-log.txt')
        text = self.ok('find', 'needle')
        self.assertNotIn('safe-looking', text)
        self.assertIn('Removed 1 stored file(s) after finding secrets.\n', text)
        self.assertIn('needle visible', text)
        self.assertFalse(private.exists())
        self.assertTrue(safe.exists())
        self.assertLessEqual(len(text.encode()), 4096)
        self.assertTrue(text.endswith('item(s) omitted. Use --full.\n'))
        self.assertEqual(self.ok('find', 'needle', '--full').count('needle visible'), 200)

    def test_show_reopens_a_record_beside_an_unknown_entry(self):
        saved = self.saved('sample line\n')
        stray = self.store / 'notes'
        stray.mkdir()
        out = types.SimpleNamespace(buffer=io.BytesIO())
        err = io.StringIO()
        with saved.open('rb') as stream, mock.patch.object(sys, 'stdin', types.SimpleNamespace(buffer=stream)), \
                mock.patch.object(sys, 'stdout', out), contextlib.redirect_stderr(err):
            code = output.main(['show', '--lines', '1-1'])
        self.assertEqual(code, 0)
        self.assertEqual(out.buffer.getvalue(), b'sample line\n')
        self.assertTrue(stray.is_dir())

    def test_show_scans_a_redirected_store_record_before_printing(self):
        private = self.saved('safe-looking line\n' + ''.join(('sk', '-', 'Z9' * 14)) + '\n')
        out = types.SimpleNamespace(buffer=io.BytesIO())
        with private.open('rb') as stream, mock.patch.object(sys, 'stdin', types.SimpleNamespace(buffer=stream)), \
                mock.patch.object(sys, 'stdout', out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(output.main(['show', '--lines', '1-1']), 2)
        self.assertEqual(out.buffer.getvalue(), b'')
        self.assertFalse(private.exists())

    def test_pipe_keeps_heavy_gate_decision(self):
        for command, denial in (('docker compose up', True), ('docker ps', False)):
            with self.subTest(command=command):
                self.assertEqual(heavy_gate_hook.decide(command, []), denial)
                self.assertEqual(
                    heavy_gate_hook.decide(command + ' | python3 output.py show --match x', []), denial)

    def test_large_inputs(self):
        line = b'ordinary completed task with several words and a status marker\n'
        last = b'needle\n'
        count, rest = divmod(5_000_000 - len(last), len(line))
        padding = b' ' * (rest - 1) + b'\n' if rest else b''
        data = line * count + padding + last
        start = time.perf_counter()
        self.assertTrue(self.ok('show', '--match', 'needle', data=data).endswith(': needle\n'))
        show = time.perf_counter() - start
        count, rest = divmod(100_000 - len(last), len(line))
        content = (line * count + b' ' * rest).decode()
        for number in range(1, 51):
            self.saved(content + ('needle\n' if number == 50 else 'normal\n'), f'{number}-log.txt')
        start = time.perf_counter()
        self.assertIn('/50-log.txt:', self.ok('find', 'needle'))
        find = time.perf_counter() - start
        print(f'5 MB show: {show:.3f}s. 50 x 100 KB find: {find:.3f}s.')
        self.assertLess(show, 2)
        self.assertLess(find, 2)


if __name__ == '__main__':
    unittest.main()
