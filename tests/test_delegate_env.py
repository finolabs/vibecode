"""The dispatch wrapper's `ended` line: synthetic data roots and environments only."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock
from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import delegate_env
import quota_probe
import agent_processes
import away_lease
import log_scan

DISPATCH = 'd20261112-101500-abcd'
MARKER = 'synthetic-child-marker'


class EndedLineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.home = account(self, base / 'home')
        self.ledger = self.home / '.finolabs/vibecode/ledger.jsonl'
        self.ledger.parent.mkdir(parents=True, mode=0o700)
        self.home.joinpath('.finolabs').chmod(0o700)
        self.starts = {family: {'event': 'start', 'id': ident, 'agent': family, 'model': 'synthetic-model'}
                       for family, ident in [('codex', DISPATCH), ('antigravity', 'd20261112-101500-dcba')]}
        self.write_starts()
        self.programs = {}
        for family, name in [('codex', 'codex'), ('antigravity', 'agy')]:
            program = base / name
            program.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} \"$@\"\n")
            program.chmod(0o700)
            self.programs[family] = str(program)
        self.ledger.chmod(0o600)
        self.logs = base / 'logs'
        self.source = {'PATH': os.defpath, 'HOME': str(self.home), 'LANG': 'C', 'TMPDIR': str(base)}
        # Permit the system temporary ancestors while checking the synthetic files.
        ancestors = {p.stat().st_ino for p in base.parents if p.stat().st_mode & 0o022}
        original = os.fstat
        def fstat(fd):
            info = original(fd)
            if info.st_ino in ancestors and stat.S_ISDIR(info.st_mode):
                fields = list(info)
                fields[0] &= ~0o022
                return os.stat_result(fields)
            return info
        for obj, attr, handler in (
            (quota_probe, 'excluded', lambda path: None),
            (os, 'fstat', fstat),
        ):
            patch = mock.patch.object(obj, attr, side_effect=handler)
            patch.start()
            self.addCleanup(patch.stop)
        self.real_start_drain = delegate_env.start_event_drain
        drain = mock.patch.object(delegate_env, 'start_event_drain')
        self.start_drain = drain.start()
        self.addCleanup(drain.stop)

    def write_starts(self):
        self.ledger.write_text(''.join(json.dumps(row) + '\n' for row in self.starts.values()))

    def run_wrapper(self, child, dispatch=DISPATCH, prefix=(), family='codex', options=(), suffix=(), before_family=()):
        source = {**self.source, "PATH": str(self.home.parent) + os.pathsep + os.defpath}
        if dispatch is not None:
            source['FNL_DISPATCH_ID'] = self.starts[family]['id'] if dispatch == DISPATCH else dispatch
        argv = ['delegate_env.py', *before_family, '--family', family, *options, '--', *prefix, self.programs[family],
                '-I', '-c', child, MARKER, '--model', 'synthetic-model', *suffix]
        with mock.patch.dict(os.environ, source, clear=True), mock.patch.object(sys, 'argv', argv), \
                mock.patch.object(log_scan, 'run_log_folder', return_value=self.logs):
            return delegate_env.main()

    def test_brief_file_is_one_literal_argument_and_logs_are_private(self):
        self.record_program()
        brief = self.home.parent / 'brief.txt'
        brief.write_text("line one\n$(synthetic command) and 'quoted text'", encoding='utf-8')
        self.starts['codex'].update(slug='synthetic-task', log_stem=log_scan.run_log_folder_key(self.logs))
        self.write_starts()
        options = ('--dispatch-id', DISPATCH, '--brief-file', str(brief), '--save-log')
        child = "import sys; print(sys.argv[-1] == " + repr(brief.read_text()) + "); print('diagnostic', file=sys.stderr)"
        with mock.patch.object(log_scan, 'main_run_log_folder', return_value=self.logs):
            self.assertEqual(self.run_wrapper(child, options=options, suffix=('{brief}',)), 0)
        output = self.logs / f'{DISPATCH}-synthetic-task.log'
        errors = self.logs / f'{DISPATCH}-synthetic-task.err'
        self.assertEqual(output.read_text(), 'True\n')
        self.assertEqual(errors.read_text(), 'diagnostic\n')
        self.assertEqual([stat.S_IMODE(path.stat().st_mode) for path in (output, errors)], [0o600, 0o600])
        self.assertNotIn('synthetic command', self.ledger.read_text())

    def test_brief_file_refuses_invalid_input_with_a_fixed_line(self):
        brief = self.home.parent / 'brief.txt'
        options = ('--brief-file', str(brief))
        brief.write_text('synthetic brief')
        link = brief.with_name('link.txt')
        link.symlink_to(brief)
        placeholder = ': with --brief-file, the child command needs exactly one {brief} argument after the program'
        unsafe = ': the brief file must be at most 256 KiB and not writable by others'
        for flags, suffix, reason in ((options, (), placeholder), (options, ('{brief}', '{brief}'), placeholder),
                                      (('--brief-file', 'brief.txt'), ('{brief}',), ': --brief-file needs an absolute path'),
                                      (('--brief-file', str(link)), ('{brief}',), '')):
            with self.subTest(flags=flags, suffix=suffix), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(self.run_wrapper('raise SystemExit(9)', options=flags, suffix=suffix), 125)
                self.assertEqual(err.getvalue(), f'delegate_env: refused{reason}\n')
        # Undecodable bytes and a hard link are refused outside this script, so their line stays bare.
        for contents, mode, reason in ((b'', 0o600, ': the brief file is empty, holds a NUL byte or is over 256 KiB'), (b'\xff', 0o600, ''),
                                       (b'a' * (256 * 1024 + 1), 0o600, unsafe), (b'brief', 0o622, unsafe),
                                       (b'brief', 0o600, '')):
            brief.write_bytes(contents)
            brief.chmod(mode)
            if contents == b'brief' and mode == 0o600:
                os.link(brief, brief.with_name('hardlink.txt'))
            with self.subTest(size=len(contents), mode=mode), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(self.run_wrapper('raise SystemExit(9)', options=options, suffix=('{brief}',)), 125)
                self.assertEqual(err.getvalue(), f'delegate_env: refused{reason}\n')

    def test_a_brief_behind_a_parent_link_needs_a_place_only_this_user_can_write(self):
        self.record_program()
        base = self.home.parent
        for name, mode, want in (('private', 0o700, 0), ('shared', 0o777, 125)):
            folder = base / name
            (folder / 'inner').mkdir(parents=True, mode=0o700)
            folder.chmod(mode)
            for path in ('brief.txt', 'inner/brief.txt'):
                (folder / path).write_text('synthetic brief')
            link = base / (name + '-link')
            link.symlink_to(folder)
            for path in (link / 'brief.txt', link / 'inner/brief.txt'):
                with self.subTest(path=str(path.relative_to(base))), contextlib.redirect_stderr(io.StringIO()) as err:
                    self.write_starts()
                    self.assertEqual(self.run_wrapper('pass', options=('--brief-file', str(path)), suffix=('{brief}',)), want)
                    self.assertEqual(err.getvalue(), '' if want == 0 else 'delegate_env: refused: the brief file is '
                                     'behind a link to a place another user can write\n')

    @unittest.skipUnless(os.path.realpath(tempfile.gettempdir()).startswith(('/private/tmp/', '/private/var/')),
                         "needs a temporary folder behind macOS's own /tmp or /var link")
    def test_a_brief_behind_the_links_of_macos_is_read(self):
        with tempfile.NamedTemporaryFile('w') as brief:
            brief.write('synthetic brief')
            brief.flush()
            path = os.path.realpath(brief.name).removeprefix('/private')
            self.assertEqual(delegate_env.read_brief(path), 'synthetic brief')

    def test_save_log_without_a_prepared_log_names_the_cause_and_the_fix(self):
        unprepared = ('delegate_env: refused: --save-log needs a log prepared at the start, and this run has none; '
                      'record it again with ledger.py start --checkout <its checkout>, or launch without --save-log\n')
        elsewhere = ('delegate_env: refused: the log prepared for this run belongs to another checkout; launch from a '
                     'checkout of the repository the run was recorded for\n')
        for fields, expected in (
            ({'slug': 'synthetic-task'}, unprepared),
            ({'slug': 'synthetic-task', 'log_stem': log_scan.run_log_folder_key(self.home / 'other')}, elsewhere),
        ):
            with self.subTest(fields=sorted(fields)):
                self.starts['codex'] = {'event': 'start', 'id': DISPATCH, 'agent': 'codex', 'model': 'synthetic-model', **fields}
                self.write_starts()
                with mock.patch.object(log_scan, 'main_run_log_folder', return_value=self.logs), \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(self.run_wrapper('raise SystemExit(9)', options=('--save-log',)), 125)
                self.assertEqual(err.getvalue(), expected)
                self.assertFalse(self.logs.exists())
                self.assertEqual(len(self.lines()), 2)

    def test_the_wrappers_own_refusals_name_their_cause(self):
        for kwargs, reason in (
            (dict(options=('--hard-cap-minutes', '0')), '--hard-cap-minutes takes a whole number from 1 to 1440'),
            (dict(options=('--hard-cap-minutes', 'synthetic-secret')), '--hard-cap-minutes takes a whole number from 1 to 1440'),
            (dict(options=('--claude-config-dir', '/synthetic')), '--claude-config-dir applies only to --family claude'),
            (dict(options=('--codex-home', '/synthetic'), family='antigravity'), '--codex-home applies only to --family codex'),
        ):
            with self.subTest(kwargs=kwargs), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(self.run_wrapper('raise SystemExit(9)', **kwargs), 125)
                self.assertEqual(err.getvalue(), f'delegate_env: refused: {reason}\n')
        with mock.patch.object(sys, 'argv', ['delegate_env.py', '--family', 'codex']), \
                mock.patch.dict(os.environ, self.source, clear=True), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(delegate_env.main(), 125)
        self.assertEqual(err.getvalue(), 'delegate_env: refused: no child command after --\n')

    def test_an_error_from_another_module_keeps_the_bare_line(self):
        with mock.patch.object(delegate_env.run_env, 'environment', side_effect=ValueError('synthetic detail')), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.run_wrapper('raise SystemExit(9)'), 125)
        self.assertEqual(err.getvalue(), 'delegate_env: refused\n')

    def test_open_log_folder_names_the_fix_and_open_parent_is_accepted(self):
        self.logs = self.home.parent / '.finolabs' / 'logs'
        self.logs.mkdir(parents=True)
        self.logs.parent.chmod(0o755)
        self.logs.chmod(0o755)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.run_wrapper('raise SystemExit(9)'), 125)
        self.assertEqual(err.getvalue(), f'delegate_env: refused: {log_scan.FOLDER_REFUSED}\n')
        self.assertIn('chmod 700', err.getvalue())
        self.logs.chmod(0o700)
        self.assertEqual(self.run_wrapper('raise SystemExit(9)'), 9)

    def test_save_log_routes_wrapper_refusal_to_the_error_file(self):
        self.starts['codex'].update(slug='synthetic-task', log_stem=log_scan.run_log_folder_key(self.logs))
        self.write_starts()
        with mock.patch.object(delegate_env.sandbox_policy, 'prepare', side_effect=ValueError), \
                mock.patch.object(log_scan, 'main_run_log_folder', return_value=self.logs), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.run_wrapper('raise SystemExit(9)', options=('--save-log',)), 125)
        self.assertEqual(err.getvalue(), '')
        self.assertEqual((self.logs / f'{DISPATCH}-synthetic-task.err').read_text(), 'delegate_env: refused\n')
        ended = json.loads(self.ledger.read_text().splitlines()[-1])
        self.assertEqual((ended['event'], ended['id'], ended['exit'], ended['cause']), ('ended', DISPATCH, 125, 'launch'))

    def test_a_refusal_that_ends_the_run_records_its_cause_and_one_that_can_start_again_does_not(self):
        unavailable = delegate_env.sandbox_policy.Unavailable
        self.starts['codex'].update(slug='synthetic-task', log_stem=log_scan.run_log_folder_key(self.logs))
        for error, options, cause in (
            (unavailable('login blocked in the sandbox'), (), 'login'),
            (unavailable('self-test failed in the sandbox'), (), 'sandbox'),
            (unavailable('policy refused'), ('--save-log',), 'sandbox'),
            (unavailable('another checkout'), ('--save-log',), 'launch'),
            (unavailable('no checkout'), ('--save-log',), 'launch'),
            (OSError('synthetic'), ('--save-log',), 'launch'),
            (unavailable('policy refused'), (), None),
            (unavailable('another checkout'), (), None),
            (OSError('synthetic'), (), None),
        ):
            with self.subTest(error=str(error), options=options):
                self.write_starts()
                shutil.rmtree(self.logs, ignore_errors=True)
                with mock.patch.object(delegate_env.sandbox_policy, 'prepare', side_effect=error), \
                        mock.patch.object(log_scan, 'main_run_log_folder', return_value=self.logs), \
                        contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(self.run_wrapper('raise SystemExit(9)', options=options), 125)
                found = [line for line in self.lines() if line['event'] == 'ended']
                self.assertEqual([(line['exit'], line['cause']) for line in found], [] if cause is None else [(125, cause)])
                self.start_drain.assert_not_called()
                if cause is None:
                    self.assertEqual(self.run_wrapper('raise SystemExit(0)'), 0)
                    self.start_drain.reset_mock()

    def test_a_failure_after_the_child_started_never_reads_as_a_refusal(self):
        self.starts['codex'].update(slug='synthetic-task', log_stem=log_scan.run_log_folder_key(self.logs))
        self.write_starts()
        with mock.patch.object(delegate_env, 'watch_load', side_effect=OSError('synthetic')), \
                mock.patch.object(log_scan, 'main_run_log_folder', return_value=self.logs):
            self.assertEqual(self.run_wrapper('pass', options=('--hard-cap-minutes', '5', '--save-log')), 125)
        self.assertEqual([line for line in self.lines() if line['event'] == 'ended'], [])

    def test_save_log_refuses_an_existing_file_and_keeps_the_dispatch_open(self):
        self.starts['antigravity'].update(slug='synthetic-task', log_stem=log_scan.run_log_folder_key(self.logs))
        self.write_starts()
        ident = self.starts['antigravity']['id']
        self.logs.mkdir(mode=0o700)
        output = self.logs / f'{ident}-synthetic-task.json'
        errors = self.logs / f'{ident}-synthetic-task.err'
        errors.write_text('existing')
        options = ('--save-log',)
        with mock.patch.object(log_scan, 'main_run_log_folder', return_value=self.logs):
            self.assertEqual(self.run_wrapper('raise SystemExit(9)', family='antigravity', options=options), 125)
            self.assertFalse(output.exists())
            self.assertEqual(errors.read_text(), 'existing')
            errors.unlink()
            self.assertEqual(self.run_wrapper("print('synthetic output')", family='antigravity', options=options), 0)
        self.assertEqual(output.read_text(), 'synthetic output\n')

    def record_program(self):
        import hashlib
        path = self.programs['codex']
        target = str(Path(path).resolve())
        digest = hashlib.sha256(target.encode()).hexdigest()
        (self.ledger.parent / 'host.md').write_text(
            f'## Quota probe\n- Quota probe: on\n- Date: 2026-12-08\n- Agents: codex\n'
            f'- Executable codex: {path}\n- Resolved codex: {target}\n- Resolved digest codex: {digest}\n')

    def test_dispatch_environment_preserves_approved_names_in_settings_state(self):
        import settings

        host = self.ledger.parent / 'host.md'
        host.write_text('## Delegate environment\n- codex: SYNTHETIC_FLAG\n')
        source = {**self.source, 'SYNTHETIC_FLAG': '1', 'UNLISTED_FLAG': '2'}
        legacy = delegate_env.environment('codex', source=source)
        self.assertEqual(legacy['SYNTHETIC_FLAG'], '1')
        self.assertNotIn('UNLISTED_FLAG', legacy)
        stored, text = settings.build_conversion(host.read_bytes(), settings.datetime.date(2026, 12, 8))
        host.write_bytes(text)
        path = self.ledger.parent / 'settings.json'
        path.write_bytes(stored)
        path.chmod(0o600)
        with mock.patch.object(settings, '_TEST_JSON_PATH', True):
            self.assertEqual(delegate_env.environment('codex', source=source), legacy)

    def test_argument_id_reaches_child_and_ended_record(self):
        self.record_program()
        for inherited in (None, DISPATCH):
            self.write_starts()
            code = self.run_wrapper(f'import os; assert os.environ["FNL_DISPATCH_ID"] == {DISPATCH!r}',
                                    dispatch=inherited, options=['--dispatch-id', DISPATCH])
            self.assertEqual(code, 0)
            self.assertEqual((self.lines()[-1]['id'], self.lines()[-1]['exit']), (DISPATCH, 0))

    def test_quota_exception_is_a_ledger_start_fact_and_the_wrapper_does_not_check_quota(self):
        import quota_probe

        self.record_program()
        self.starts['codex']['quota_exception'] = 'owner'
        self.write_starts()
        with mock.patch.object(quota_probe, 'quota_state', side_effect=AssertionError('wrapper checked quota')), \
                mock.patch.object(quota_probe, 'ask', side_effect=AssertionError('wrapper ran a probe')):
            self.assertEqual(self.run_wrapper('pass', options=['--dispatch-id', DISPATCH]), 0)
        self.assertEqual(self.lines()[-1]['event'], 'ended')

    def test_conflicting_or_invalid_argument_id_is_refused_before_launch(self):
        self.record_program()
        for arg, inherited, reason in [
            (DISPATCH, 'd20261112-101500-dcba', '--dispatch-id differs from the inherited FNL_DISPATCH_ID'),
            ('invalid', None, '--dispatch-id is not an id that ledger.py start writes'),
        ]:
            with contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(self.run_wrapper('pass', dispatch=inherited, options=['--dispatch-id', arg]), 125)
            self.assertEqual(error.getvalue(), f'delegate_env: refused: {reason}\n')
            self.assertEqual(len(self.lines()), 2)

    def test_argument_id_requires_first_path_executable(self):
        self.record_program()
        other = self.home / 'codex'
        other.write_text('#!/bin/sh\nexit 9\n')
        other.chmod(0o700)
        self.programs['codex'] = str(other)
        with contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(self.run_wrapper('pass', options=['--dispatch-id', DISPATCH]), 125)
        self.assertEqual(error.getvalue(), 'delegate_env: refused: the child command must start with the family program found on PATH\n')
        self.assertEqual(len(self.lines()), 2)

    def test_dispatch_program_follows_a_versioned_path_upgrade(self):
        program = Path(self.programs['codex'])
        old = program.with_name('0.178.0')
        new = program.with_name('0.179.0')
        for target in (old, new):
            target.write_bytes(b'synthetic binary')
            target.chmod(0o700)
        program.unlink()
        program.symlink_to(old)
        self.record_program()
        program.unlink()
        program.symlink_to(new)
        with mock.patch.dict(os.environ, {'PATH': str(program.parent)}, clear=True):
            self.assertEqual(delegate_env.check_dispatch_program('codex', ['codex']), (str(program), [str(new)]))

    def test_dispatch_program_refuses_a_git_worktree(self):
        self.assert_unsafe_dispatch_program('repository', lambda path: (path.parent / '.git').mkdir())

    def test_dispatch_program_refuses_a_world_writable_file(self):
        self.assert_unsafe_dispatch_program('mode', lambda path: path.chmod(0o707))

    def assert_unsafe_dispatch_program(self, cause, make_unsafe):
        program = Path(self.programs['codex'])
        program.unlink()
        program.write_bytes(b'synthetic binary')
        program.chmod(0o700)
        self.record_program()
        make_unsafe(program)
        with mock.patch.dict(os.environ, {'PATH': str(program.parent)}, clear=True), \
                self.assertRaisesRegex(ValueError, cause):
            delegate_env.check_dispatch_program('codex', [str(program)])

    def test_argument_form_reserves_wrapper_options_and_one_delimiter(self):
        self.record_program()
        ident = ['--dispatch-id', DISPATCH]
        cap = ['--hard-cap-minutes', '1']
        order = ': invalid wrapper argument order or format'
        delimiter = ': extra -- inside the child command'
        for kwargs, reason in [
            (dict(before_family=ident), order),
            (dict(options=[*ident, '--family', 'codex']), order),
            (dict(options=ident + ident), order),
            (dict(options=ident + cap + cap), order),
            (dict(options=[*ident, '--codex-home', 'first', '--codex-home', 'last']), order),
            (dict(options=[*ident, '--hard-cap-minutes', '--family']), ''),
            (dict(options=['--dispatch-id', '--hard-cap-minutes']), ''),
            (dict(options=[*ident, '--']), delimiter),
            (dict(options=ident + cap + ['--']), delimiter),
            (dict(options=ident + cap + ['--family', 'codex']), order),
            *((dict(options=ident, suffix=[word]), ': a wrapper option is repeated inside the child command') for word in
               ('--family', '--family=codex', '--dispatch-id', '--hard-cap-minutes')),
        ]:
            self.write_starts()
            with self.subTest(kwargs=kwargs), contextlib.redirect_stderr(io.StringIO()) as error:
                try:
                    code = self.run_wrapper('pass', **kwargs)
                except SystemExit as refused:
                    code = refused.code
                self.assertEqual(code, 125)
                self.assertEqual(error.getvalue(), f'delegate_env: refused{reason}\n')
                self.assertEqual(len(self.lines()), 2)

    def test_wrapper_reports_argument_order_and_child_delimiter_separately(self):
        self.record_program()
        ident = ['--dispatch-id', DISPATCH]
        cases = (
            (dict(before_family=ident), 'invalid wrapper argument order or format'),
            (dict(options=ident, suffix=['--', 'synthetic prompt']), 'extra -- inside the child command'),
        )
        for kwargs, reason in cases:
            with self.subTest(reason=reason), contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(self.run_wrapper('pass', **kwargs), 125)
                self.assertEqual(error.getvalue(), f'delegate_env: refused: {reason}\n')
                self.assertEqual(len(self.lines()), 2)

    def test_argument_id_refuses_a_non_path_alias_to_the_same_binary(self):
        self.record_program()
        alias = self.home / 'codex'
        alias.symlink_to(self.programs['codex'])
        self.programs['codex'] = str(alias)
        with contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(self.run_wrapper('pass', options=['--dispatch-id', DISPATCH]), 125)
        self.assertEqual(error.getvalue(), 'delegate_env: refused: the child command must start with the family program found on PATH\n')
        self.assertEqual(len(self.lines()), 2)

    def test_argument_id_only_accepts_the_headless_antigravity_executable(self):
        desktop = [sys.executable, str(self.home / 'desktop.mjs')]
        with mock.patch.object(delegate_env.sandbox_policy, 'configuration', return_value={'desktop': desktop}), \
                mock.patch.dict(os.environ, self.source, clear=True), self.assertRaises(ValueError):
            delegate_env.check_dispatch_program('antigravity', desktop)

    def test_cap_bounds_and_optional_macos_awake_helper(self):
        for value in ('0', '1441', '1.5', 'later'):
            self.assertEqual(self.run_wrapper('pass', options=['--hard-cap-minutes', value]), 125)
        for value, failed in [('1', True), ('1440', False)]:
            self.write_starts()
            child, awake = mock.Mock(pid=123), mock.Mock()
            child.poll.return_value = 0
            child.wait.return_value = 0
            with mock.patch.object(sys, 'platform', 'darwin'), mock.patch.object(
                    subprocess, 'Popen', side_effect=[child, OSError() if failed else awake]) as spawn:
                # A capped prefix dispatch may still put the cap before the family.
                self.assertEqual(self.run_wrapper('pass', before_family=['--hard-cap-minutes', value]), 0)
            self.assertTrue(spawn.call_args_list[0].kwargs['start_new_session'])
            self.assertEqual(spawn.call_args_list[1].args[0], ['/usr/bin/caffeinate', '-i', '-w', '123'])
            self.assertEqual(spawn.call_args_list[1].kwargs['env'], {})
            self.assertEqual(self.lines()[-1]['exit'], 0)

    def lines(self):
        return [json.loads(line) for line in self.ledger.read_text().splitlines()]

    def test_routed_launch_requires_a_matching_open_start_and_model(self):
        executable = self.home / 'codexalt'
        executable.write_text('#!/bin/sh\nexit 3\n')
        executable.chmod(0o700)
        start = {'event': 'start', 'id': DISPATCH, 'agent': 'codex', 'install': 'codexalt', 'model': 'gpt-6.2-sol'}
        for ident, records, family, options, want in [
            (None, [start], 'codex', ['-m', 'gpt-6.2-sol'], 125),
            (DISPATCH, [], 'codex', ['-m', 'gpt-6.2-sol'], 125),
            (DISPATCH, [start, {'event': 'finish', 'id': DISPATCH}], 'codex', ['-m', 'gpt-6.2-sol'], 125),
            (DISPATCH, [{**start, 'install': 'codex'}], 'codex', ['-m', 'gpt-6.2-sol'], 125),
            (DISPATCH, [start, start], 'codex', ['-m', 'gpt-6.2-sol'], 125),
            (DISPATCH, [start], 'claude', ['--model', 'gpt-6.2-sol'], 125),
            (DISPATCH, [{**start, 'agent': 'claude'}], 'claude', ['--model', 'gpt-6.2-sol'], 125),
            (DISPATCH, [start], 'codex', ['--model', 'gpt-6.2-astra'], 125),
            (DISPATCH, [start], 'codex', [], 125),
            (DISPATCH, [start], 'codex', ['-m', 'gpt-6.2-sol', '--model=gpt-6.2-astra'], 125),
            (DISPATCH, [start], 'codex', ['--', '--model', 'gpt-6.2-sol'], 125),
            (DISPATCH, [start], 'codex', ['--model=gpt-6.2-sol'], 3),
        ]:
            with self.subTest(ident=ident, records=records, family=family, options=options):
                before = ''.join(json.dumps(row) + '\n' for row in records)
                self.ledger.write_text(before)
                source = dict(self.source)
                if ident is not None:
                    source['FNL_DISPATCH_ID'] = ident
                argv = ['delegate_env.py', '--family', family, '--', str(executable), 'exec', *options]
                with mock.patch.dict(os.environ, source, clear=True), mock.patch.object(sys, 'argv', argv), \
                        mock.patch.object(log_scan, 'run_log_folder', return_value=self.logs):
                    self.assertEqual(delegate_env.main(), want)
                if want == 125:
                    self.assertEqual(self.ledger.read_text(), before)

    def test_claude_and_antigravity_model_forms_and_zcode_routed_install(self):
        for family, name, model, args, want in [
            ('claude', 'claudealt', 'synthetic-model', ['-m', 'synthetic-model'], 3),
            ('antigravity', 'agy', 'synthetic-model', ['--model', 'synthetic-model'], 3),
            ('antigravity', 'agy', 'synthetic-model', ['-m', 'synthetic-model'], 125),
            ('antigravity', 'agybird.mjs', 'app', ['--via', 'desktop'], 3),
            ('antigravity', 'agybird.mjs', 'other-model', ['--via', 'desktop'], 125),
            ('zcode', 'zcode', 'default', [], 3),
            ('zcode', 'zcodealt', 'default', [], 3),
            ('zcode', 'zcodeother', 'default', [], 125),
        ]:
            with self.subTest(family=family, args=args, record_model=model):
                executable = self.home / name
                executable.write_text('#!/bin/sh\nexit 3\n')
                executable.chmod(0o700)
                record = {'event': 'start', 'id': DISPATCH, 'agent': family, 'model': model}
                if name in ('claudealt', 'zcodealt'):
                    record['install'] = name
                self.ledger.write_text(json.dumps(record) + '\n')
                source = dict(self.source)
                source['FNL_DISPATCH_ID'] = DISPATCH
                argv = ['delegate_env.py', '--family', family, '--', str(executable), *args]
                with mock.patch.dict(os.environ, source, clear=True), mock.patch.object(sys, 'argv', argv), \
                        mock.patch.object(log_scan, 'run_log_folder', return_value=self.logs):
                    self.assertEqual(delegate_env.main(), want)

    def test_documented_headless_forms_pass_resolved_model_and_effort(self):
        from tests.decision_matrix_fixture import dm, machine, reach

        refs = ROOT / 'skills/delegate/references/agents'
        runners = (
            ('claude', 'claude-code', 'claude', 'claude-sonnet-5-5', 'high'),
            ('codex', 'codex', 'codex', 'gpt-6.2-sol', 'high'),
            ('antigravity', 'antigravity', 'agy', 'gemini-4-neon', 'high'),
            ('zcode', 'zcode', 'zcode', 'default', 'none'),
        )
        text = machine(present=tuple(r[0] for r in runners)) + reach()
        for family, doc, program, model, effort in runners:
            row = 'implement.fix' if family == 'zcode' else 'review.code'
            named = family in ('claude', 'codex')
            wanted_install = family + 'alt' if named else family
            candidates = [{'install': wanted_install, 'model': model, 'effort': effort}]
            cells = ({'1-4': candidates, '5': {'plan': True, 'run': candidates}}
                     if family == 'zcode' else {'1-5': candidates})
            data = {'schema': 1, 'consent': '2026-12-08', 'source': {'legacy_digest': None, 'converted': None},
                    'installs': {wanted_install: {'levels': [1, 5]}},
                    'rows': {row: cells}}
            source = dm.source_state(text, json.dumps(data).encode())
            self.assertEqual(source.state, 'matrix', source.note)
            ctx = dm.Context(text, source.data, source.state)
            line, = [line for line in dm.resolve_lines(ctx, source, row, 3) if ' effort=' in line]
            install, routed_model, effort_field, *_ = line.split()
            routed_effort = effort_field.removeprefix('effort=')
            self.assertEqual((install, routed_effort), (wanted_install, effort))
            expected_model = 'gemini-4-neon-high' if family == 'antigravity' else model
            self.assertEqual(routed_model, expected_model)

            doc_lines = (refs / f'{doc}.md').read_text().splitlines()
            headless_line = next(line for line in doc_lines if line.startswith('- **Headless**'))
            headless = headless_line.split('`')[1]
            wrapper, command = headless.split(' -- ', 1)
            wrapper = re.sub(r' \[--(?:claude-config-dir|codex-home) <folder>\]', '', wrapper)
            commands = [(wrapper + ' -- ' + command, False)]
            if family == 'codex':
                shared = next(line for line in doc_lines if line.startswith('- **With the shared sandbox on**'))
                flags = next(option for option in re.findall(r'`([^`]+)`', shared)
                             if option.startswith('--dangerously-bypass-'))
                commands.append((wrapper + ' -- ' + command.replace('-s workspace-write', flags), True))
            elif family != 'zcode':
                review = next(line for line in doc_lines if line.startswith('- **Review with the shared sandbox on**'))
                self.assertLess(doc_lines.index(review), doc_lines.index(headless_line))
                review = re.sub(r' \[--claude-config-dir <folder>\]', '', review.split('`')[1])
                self.assertIn('--brief-file <brief-file> --save-log -- ', review)
                commands.append((review, True))
            record = {'event': 'start', 'id': DISPATCH, 'agent': family, 'install': install,
                      'model': routed_model, 'effort': routed_effort, 'kind': 'implement'}
            if family != 'zcode':
                record.update(kind='review', pick_query={'selected_effort': routed_effort})
            executable = str(self.home / (wanted_install if named else program))
            brief = self.home / 'brief.txt'
            brief.write_text('synthetic brief')
            values = {'wrapper': 'delegate_env.py', 'id': DISPATCH, 'minutes': '1', 'runner-minutes': '1',
                      'model': routed_model, 'effort': routed_effort, 'worktree': str(self.home),
                      'last-message-file': str(self.home / 'message'), 'mode': 'edit',
                      'zcode executable': executable, 'full model id': routed_model, 'brief-file': str(brief)}
            for form, wrapped in commands:
                with self.subTest(family=family, form=form):
                    log_folder = self.logs / f'{family}-{wrapped}'
                    record.update(slug='synthetic-task', log_stem=log_scan.run_log_folder_key(log_folder))
                    full = re.sub(r'<([^>]+)>', lambda m: shlex.quote(values[m[1]]), form)
                    argv = shlex.split(full)[2:]
                    start = argv.index('--') + 1
                    # Use the routed test install from the synthetic program lookup.
                    lookup = (executable, [executable]) if argv[start] == program and family != 'zcode' else None
                    expected = [executable, *argv[start + 1:]] if lookup else argv[start:]
                    expected[expected.index('{brief}')] = 'synthetic brief'
                    sandbox = types.SimpleNamespace(
                        prefix=['synthetic-sandbox'], env={}, close=mock.Mock(),
                        policy={'filesystem': {'allowWrite': [str(self.home)]}},
                    )
                    if wrapped:
                        expected = sandbox.prefix + expected
                    if family in ('claude', 'codex'):
                        flag = '--model' if family == 'claude' else '-m'
                        self.assertEqual(expected[expected.index(flag) + 1], routed_model)
                        flag = '--effort' if family == 'claude' else '-c'
                        setting = routed_effort if family == 'claude' else f'model_reasoning_effort={routed_effort}'
                        self.assertEqual(expected[expected.index(flag) + 1], setting)
                    elif family == 'antigravity':
                        self.assertEqual(expected[expected.index('--model') + 1], routed_model)
                        self.assertTrue(routed_model.endswith('-' + routed_effort))
                    else:
                        self.assertNotIn('--model', expected)
                        self.assertNotIn('--effort', expected)
                    for change in ('valid', 'model', 'effort') if family != 'zcode' else ('valid', 'install'):
                        actual = list(argv)
                        if change == 'model':
                            actual[actual.index(routed_model, start)] = 'wrong-model'
                        elif change == 'effort':
                            if family == 'antigravity':
                                actual[actual.index(routed_model, start)] = routed_model.removesuffix('-high') + '-medium'
                            else:
                                actual[actual.index(setting, start)] = setting.replace('high', 'medium')
                        elif change == 'install':
                            actual[start] += 'alt'
                        self.ledger.write_text(json.dumps(record) + '\n')
                        with mock.patch.dict(os.environ, self.source, clear=True), \
                                mock.patch.object(sys, 'argv', actual), \
                                mock.patch.object(delegate_env, 'check_dispatch_program', return_value=lookup), \
                                mock.patch.object(delegate_env.sandbox_policy, 'prepare',
                                                  return_value=sandbox if wrapped else None), \
                                mock.patch.object(delegate_env.sandbox_policy, 'configuration',
                                                  return_value={'desktop': None} if wrapped else None), \
                                mock.patch.object(delegate_env.sandbox_self_test, 'check'), \
                                mock.patch.object(delegate_env, 'stage_event_drain', return_value=None), \
                                mock.patch.object(delegate_env, 'watch_load', return_value=None), \
                                mock.patch.object(log_scan, 'main_run_log_folder', return_value=log_folder), \
                                mock.patch.object(subprocess, 'call', return_value=0) as uncapped, \
                                mock.patch.object(subprocess, 'Popen') as child:
                            child.return_value.wait.return_value = 0
                            self.assertEqual(delegate_env.main(), 0 if change == 'valid' else 125)
                        launches = [call.args[0] for call in child.call_args_list + uncapped.call_args_list]
                        if change == 'valid':
                            self.assertEqual(launches[0], expected)
                        else:
                            self.assertEqual(launches, [])

    def test_a_gateway_launch_matches_its_raw_id_to_the_opaque_key(self):
        import hashlib
        raw = 'vendor/synthetic-model'
        key = f'gw-claudegw-{hashlib.sha256(raw.encode()).hexdigest()[:12]}'
        executable = self.home / 'claudegw'
        executable.write_text('#!/bin/sh\nexit 3\n')
        executable.chmod(0o700)
        record = {'event': 'start', 'id': DISPATCH, 'agent': 'claude', 'install': 'claudegw', 'model': key,
                  'gateway': True}
        for model, want in [(raw, 3), ('vendor/other-model', 125), (key, 125)]:
            with self.subTest(model=model):
                self.ledger.write_text(json.dumps(record) + '\n')
                argv = ['delegate_env.py', '--family', 'claude', '--', str(executable), '--model', model]
                with mock.patch.dict(os.environ, {**self.source, 'FNL_DISPATCH_ID': DISPATCH}, clear=True), \
                        mock.patch.object(sys, 'argv', argv), \
                        mock.patch.object(log_scan, 'run_log_folder', return_value=self.logs):
                    self.assertEqual(delegate_env.main(), want)

    def test_a_wrapped_review_run_names_what_it_lacks_to_post(self):
        skip, bypass = '--dangerously-skip-permissions', '--dangerously-bypass-approvals-and-sandbox'
        off = ['--settings', '{"enableTerminalSandbox": false}']
        saved = self.home / 'agy.json'
        saved.write_text('{"enableTerminalSandbox": false}')
        for family, args, gap in (
                ('antigravity', ['--mode', 'accept-edits', *off], skip),
                ('antigravity', ['--mode', 'accept-edits', skip], 'enableTerminalSandbox: false'),
                ('antigravity', [skip, '--settings', '{"enableTerminalSandbox": true}'], 'enableTerminalSandbox: false'),
                ('antigravity', [skip, '--settings', '{}'], 'enableTerminalSandbox: false'),
                ('antigravity', [skip, '--settings', str(self.home / 'missing.json')], 'enableTerminalSandbox: false'),
                ('antigravity', [skip, *off], None), ('antigravity', [skip, f'--settings={saved}'], None),
                ('codex', ['exec', '-s', 'workspace-write'], bypass), ('codex', ['exec', '--', bypass], bypass),
                ('codex', ['exec', bypass], None),
                ('claude', ['--permission-mode', 'plan'], '--permission-mode plan'),
                ('claude', ['--permission-mode=plan', '--allowedTools', 'Bash'], '--permission-mode plan'),
                ('claude', ['--allowedTools', 'Read,Grep'], 'Bash in --allowedTools'),
                ('claude', ['--allowed-tools=Read', '-p', 'Bash'], 'Bash in --allowedTools'),
                ('claude', ['--allowedTools', 'Read', 'Bash', '-p', 'x'], None),
                ('claude', ['--allowedTools', 'Read,Bash(git diff *)'], None),
                ('claude', ['--permission-mode', 'acceptEdits'], None), ('claude', ['-p', 'x'], None)):
            command = ['agy' if family == 'antigravity' else family, *args]
            with self.subTest(command=command):
                with mock.patch.object(delegate_env.sandbox_policy, 'configuration', return_value={'desktop': None}):
                    found = delegate_env.review_posting_gap(family, command)
                self.assertTrue(found is None if gap is None else found and gap in found, found)
                with mock.patch.object(delegate_env.sandbox_policy, 'configuration', return_value=None):
                    self.assertIsNone(delegate_env.review_posting_gap(family, command))

    def test_a_review_that_cannot_post_is_refused_before_any_log_and_its_id_starts_again(self):
        flag = '--dangerously-bypass-approvals-and-sandbox'
        sandbox = types.SimpleNamespace(prefix=['synthetic-sandbox'], env={}, close=mock.Mock(),
                                        policy={'filesystem': {'allowWrite': [str(self.home)]}})
        with mock.patch.object(delegate_env.sandbox_policy, 'configuration', return_value={'desktop': None}), \
                mock.patch.object(delegate_env.sandbox_policy, 'prepare', return_value=sandbox), \
                mock.patch.object(delegate_env, 'stage_event_drain', return_value=None), \
                mock.patch.object(log_scan, 'main_run_log_folder', return_value=self.logs), \
                mock.patch.object(subprocess, 'call', return_value=0) as child:
            for kind, suffix, want in (('review', (), 125), ('review', (flag,), 0), ('implement', (), 0)):
                with self.subTest(kind=kind, suffix=suffix), contextlib.redirect_stderr(io.StringIO()) as error:
                    if want == 0:
                        shutil.rmtree(self.logs, ignore_errors=True)
                    self.starts['codex'].update(kind=kind, slug='synthetic-task',
                                                log_stem=log_scan.run_log_folder_key(self.logs))
                    if not suffix:  # the second review run reuses the refused run's own id and start record
                        self.write_starts()
                    child.reset_mock()
                    self.assertEqual(self.run_wrapper('pass', options=('--save-log',), suffix=suffix), want)
                    self.assertEqual(child.called, want == 0)
                    if want:
                        self.assertEqual(error.getvalue(), 'delegate_env: refused: this review run could not post its '
                                         f'own review; add {flag}\n')
                        self.assertEqual([path for path in self.logs.rglob('*') if path.is_file()], [])

    def test_the_text_of_a_brief_never_counts_as_the_permission_to_post(self):
        self.record_program()
        flag = '--dangerously-bypass-approvals-and-sandbox'
        brief = self.home.parent / 'brief.txt'
        brief.write_text(flag)
        self.starts['codex'].update(kind='review')
        self.write_starts()
        with mock.patch.object(delegate_env.sandbox_policy, 'configuration', return_value={'desktop': None}), \
                mock.patch.object(delegate_env.sandbox_policy, 'prepare', side_effect=AssertionError('not refused')), \
                contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(self.run_wrapper('pass', options=('--brief-file', str(brief)), suffix=('{brief}',)), 125)
        self.assertEqual(error.getvalue(), 'delegate_env: refused: this review run could not post its own review; '
                         f'add {flag}\n')

    def test_borrowed_review_spawns_only_with_the_selected_effort(self):
        self.starts['codex'].update(kind='review', effort='high', pick_query={
            'requested_level': 2, 'selected_level': 3, 'nearest_level': True, 'selected_effort': 'high'})
        for suffix, accepted in (((), False), (('-c', 'model_reasoning_effort=medium'), False),
                                 (('--', '-cmodel_reasoning_effort=high'), False),
                                 (('--config=model_reasoning_effort=high', '-cmodel_reasoning_effort=low'), False),
                                 (('-c', 'model_reasoning_effort=high'), True)):
            with self.subTest(suffix=suffix), mock.patch.object(subprocess, 'call', return_value=0) as child:
                self.write_starts()
                self.assertEqual(self.run_wrapper('pass', suffix=suffix), 0 if accepted else 125)
                self.assertEqual(child.called, accepted)

    def test_review_transport_must_encode_the_selected_effort(self):
        for family, model, effort, command, expected in (
                ('claude', 'claude-sonnet-5-5', 'medium', ['claude', '--effort', 'medium'], True),
                ('claude', 'claude-sonnet-5-5', 'medium', ['claude', '--effort', 'high'], False),
                ('antigravity', 'gemini-4-neon-high', 'high', ['agy'], True),
                ('antigravity', 'gemini-4-neon-high', 'medium', ['agy'], False),
                ('antigravity', 'app', 'high', ['node', 'desktop.mjs'], False),
                ('zcode', 'default', 'medium', ['zcode'], False)):
            with self.subTest(family=family, model=model, effort=effort):
                self.assertEqual(delegate_env.review_effort(family, command, model, effort), expected)

    def test_every_family_child_gets_the_worker_signal(self):
        """docs/specs/worker-mode.md A1: names checked only; the id is validated, never compared or printed."""
        import run_env
        self.assertIn('FNL_DISPATCH_ID', run_env.BASE_NAMES)
        self.assertIn('FNL_RUN_ROLE', run_env.BASE_NAMES)
        for family, name, model, args in [
            ('claude', 'claudealt', 'synthetic-model', ['-m', 'synthetic-model']),
            ('codex', 'codex', 'synthetic-model', ['-m', 'synthetic-model']),
            ('antigravity', 'agy', 'synthetic-model', ['--model', 'synthetic-model']),
            ('antigravity', 'agybird.mjs', 'app', ['--via', 'desktop']),
            ('zcode', 'zcode', 'default', []),
        ]:
            with self.subTest(family=family, program=name):
                executable = self.home / name
                executable.write_text('#!/bin/sh\nexit 0\n')
                executable.chmod(0o700)
                record = {'event': 'start', 'id': DISPATCH, 'agent': family, 'model': model}
                if name == 'claudealt':
                    record['install'] = name
                self.ledger.write_text(json.dumps(record) + '\n')
                source = {**self.source, 'FNL_DISPATCH_ID': DISPATCH}
                argv = ['delegate_env.py', '--family', family, '--', str(executable), *args]
                with mock.patch.dict(os.environ, source, clear=True), mock.patch.object(sys, 'argv', argv), \
                        mock.patch.object(log_scan, 'run_log_folder', return_value=self.logs), \
                        mock.patch.object(subprocess, 'call', return_value=0) as child:
                    self.assertEqual(delegate_env.main(), 0)
                env = child.call_args.kwargs['env']
                self.assertTrue({'FNL_DISPATCH_ID', 'FNL_RUN_ROLE'} <= set(env))
                self.assertTrue(run_env.worker_mode(env))

    def test_worker_mode_needs_both_a_valid_id_and_the_role(self):
        import run_env
        for source, want in [({'FNL_DISPATCH_ID': DISPATCH, 'FNL_RUN_ROLE': 'worker'}, True),
                             ({'FNL_DISPATCH_ID': DISPATCH}, False),
                             ({'FNL_RUN_ROLE': 'worker'}, False),
                             ({'FNL_DISPATCH_ID': 'd2026-bad', 'FNL_RUN_ROLE': 'worker'}, False),
                             ({'FNL_DISPATCH_ID': DISPATCH, 'FNL_RUN_ROLE': 'coordinator'}, False)]:
            with self.subTest(names=sorted(source)):
                self.assertIs(run_env.worker_mode(source), want)

    def test_zcode_requires_its_own_open_start(self):
        command = ['delegate_env.py', '--family', 'zcode', '--', 'zcode']
        for dispatch in (None, DISPATCH):
            source = dict(self.source)
            if dispatch:
                source['FNL_DISPATCH_ID'] = dispatch  # a Codex start
            with self.subTest(dispatch=dispatch), mock.patch.dict(os.environ, source, clear=True), \
                    mock.patch.object(sys, 'argv', command), mock.patch.object(log_scan, 'run_log_folder', return_value=self.logs), \
                    mock.patch.object(subprocess, 'call', return_value=0) as child:
                self.assertEqual(delegate_env.main(), 125)
                child.assert_not_called()

    def test_named_install_cannot_launch_the_default_program(self):
        self.starts['codex']['install'] = 'codexalt'
        self.ledger.write_text(json.dumps(self.starts['codex']) + '\n')
        self.assertEqual(self.run_wrapper('pass'), 125)

    def test_a_second_wrapper_cannot_claim_an_in_flight_dispatch(self):
        def racing_child(*args, **kwargs):
            with mock.patch.object(subprocess, 'call', return_value=0) as second:
                self.assertEqual(self.run_wrapper('pass'), 125)
                second.assert_not_called()
            return 3
        with mock.patch.object(subprocess, 'call', side_effect=racing_child) as child:
            self.assertEqual(self.run_wrapper('pass'), 3)
        child.assert_called_once()
        self.assertEqual([r['exit'] for r in self.lines() if r['event'] == 'ended'], [3])

    def test_a_missing_route_import_gives_one_fixed_line(self):
        stderr = io.StringIO()
        with mock.patch.dict(sys.modules, {'review_route': None}), contextlib.redirect_stderr(stderr):
            self.assertEqual(self.run_wrapper('pass'), 125)
        self.assertEqual(stderr.getvalue(),
                         'delegate_env: refused: use an open dispatch id and its routed agent, install and model\n')

    def test_session_and_subagent_starts_cannot_launch_headless_claude(self):
        for agent in ('claude-session', 'subagent'):
            with self.subTest(agent=agent):
                record = {**self.starts['codex'], 'agent': agent}
                self.ledger.write_text(json.dumps(record) + '\n')
                argv = ['delegate_env.py', '--family', 'claude', '--', 'claude', '--model', record['model']]
                with mock.patch.object(sys, 'argv', argv), mock.patch.dict(os.environ,
                        {**self.source, 'FNL_DISPATCH_ID': DISPATCH}, clear=True), mock.patch.object(subprocess, 'call') as child:
                    self.assertEqual(delegate_env.main(), 125)
                    child.assert_not_called()

    def test_folder_launches_spend_only_the_routed_install(self):
        for family, option, field in (('codex', '--codex-home', 'Codex home'),
                                      ('claude', '--claude-config-dir', 'Claude config')):
            default = self.home / ('.' + family)
            alt = self.home / (family + '-alt')
            default.mkdir()
            alt.mkdir()
            host = ('## Quota probe\n- Quota probe: on\n- Date: 2026-11-01\n'
                    f'- Agents: {family}\n- {field}: default: {default}\n- {field}: alt: {alt}\n')
            (self.ledger.parent / 'host.md').write_text(host)
            for install, program, folder, want in (
                    (family, family, default, 3), (family + 'alt', family, alt, 3),
                    (family, family, alt, 125), (family + 'alt', family, default, 125),
                    (family + 'alt', family, self.home, 125), (family + 'alt', family + 'alt', alt, 3),
                    (family + 'alt', family + 'alt', default, 125)):
                with self.subTest(family=family, install=install, program=program, folder=folder):
                    record = {**self.starts['codex'], 'agent': family, 'install': install}
                    self.ledger.write_text(json.dumps(record) + '\n')
                    argv = ['delegate_env.py', '--family', family, option, str(folder), '--', program,
                            '--model', record['model']]
                    with mock.patch.dict(os.environ, {**self.source, 'FNL_DISPATCH_ID': DISPATCH}, clear=True), \
                            mock.patch.object(sys, 'argv', argv), mock.patch.object(subprocess, 'call', return_value=3) as child, \
                            mock.patch.object(log_scan, 'run_log_folder', return_value=self.logs):
                        self.assertEqual(delegate_env.main(), want)
                        self.assertEqual(child.call_count, int(want == 3))
            if family == 'claude':
                other = self.home / 'claude-other'
                other.mkdir()
                (self.ledger.parent / 'host.md').write_text(host + f'- Claude config: claudealt: {other}\n')
                with self.assertRaises(delegate_env.RouteRefused):
                    delegate_env.launch_install(family, family, str(alt))
            if family == 'codex':
                (self.ledger.parent / 'host.md').write_text(host + '\n## Delegate environment\n- codex: CODEX_HOME\n')
                self.source['CODEX_HOME'] = str(alt)
                self.write_starts()
                self.assertEqual(self.run_wrapper('pass'), 125)
                del self.source['CODEX_HOME']

    def test_the_ended_line_holds_the_childs_exit_code_and_nothing_else(self):
        self.assertEqual(self.run_wrapper('import sys; sys.exit(3)'), 3)
        ended = self.lines()[-1]
        self.assertEqual(set(ended), {'event', 'id', 'ts', 'exit'})
        self.assertEqual((ended['event'], ended['id'], ended['exit']), ('ended', DISPATCH, 3))
        text = self.ledger.read_text()
        for leaked in (MARKER, 'sys.exit', sys.executable, str(self.home)):
            self.assertNotIn(leaked, text)  # no command text, output or path
        self.assertEqual(self.run_wrapper('pass'), 125)
        self.assertEqual(self.lines()[-1], ended)
        self.start_drain.assert_called_once_with(DISPATCH, mock.ANY)

    def test_slow_noisy_drain_starts_after_ended_and_does_not_hold_up_the_wrapper(self):
        popen = subprocess.Popen
        workers = []
        launches = []
        ready = self.home / 'drain-ready'
        worker = ('import os, pathlib, sys, time; assert os.read(0, 1) == b""; '
                  'os.write(1, b"drain stdout"); os.write(2, b"drain stderr"); '
                  'pathlib.Path(sys.argv[1]).touch(); time.sleep(30)')

        def launch(argv, **options):
            launches.append((argv, self.lines()[-1], options))
            process = popen([sys.executable, '-I', '-c', worker, str(ready)], **options)
            workers.append(process)
            self.addCleanup(process.wait, 5)
            self.addCleanup(process.kill)
            return process

        def start_drain(ident, script):
            # Never forward the real drain command, even if its argv changes.
            with mock.patch.object(subprocess, 'Popen', side_effect=launch):
                return self.real_start_drain(ident, script)

        self.start_drain.side_effect = start_drain
        child = ('import os, sys; os.write(1, b"child stdout"); os.write(2, b"child stderr"); sys.exit(7)')
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            saved = [os.dup(fd) for fd in (1, 2)]
            try:
                os.dup2(out.fileno(), 1)
                os.dup2(err.fileno(), 2)
                before = time.monotonic()
                code = self.run_wrapper(child)
                elapsed = time.monotonic() - before
                deadline = time.monotonic() + 5
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
            finally:
                for fd, original in zip((1, 2), saved):
                    os.dup2(original, fd)
                    os.close(original)
            out.seek(0)
            err.seek(0)
            self.assertEqual((out.read(), err.read()), (b'child stdout', b'child stderr'))
        self.assertEqual(code, 7)
        self.assertLess(elapsed, 5)
        self.assertTrue(ready.exists())
        process, = workers
        self.assertIsNone(process.poll())
        (argv, ended, options), = launches
        staged = self.ledger.parent / 'state' / Path(argv[2]).parent.name / 'event_drain.py'
        self.assertEqual(argv, [sys.executable, '-I', str(staged), DISPATCH])
        self.assertTrue(staged.parent.name.startswith('drain-'))
        self.assertEqual((ended['event'], ended['id'], ended['exit']), ('ended', DISPATCH, 7))
        self.assertTrue(options['start_new_session'])
        self.assertEqual([options[stream] for stream in ('stdin', 'stdout', 'stderr')], [subprocess.DEVNULL] * 3)
        self.assertEqual(set(options['env']), set())

    def test_the_drain_runs_from_a_private_copy_taken_before_the_child_starts(self):
        # The host runs the worker and its sibling imports with the wrapper's rights, so the drain runs only from an
        # owner-only copy made before the child starts: a module the child rewrites afterwards is never executed.
        source = self.home / 'plugin'
        source.mkdir()
        for name in ('event_drain.py', 'data_root.py'):
            source.joinpath(name).write_bytes((ROOT / 'skills/delegate/scripts' / name).read_bytes())
        sibling = source / 'ledger.py'
        sibling.write_text('ORIGINAL = True\n')
        launches = []

        def start_drain(ident, script):
            with mock.patch.object(subprocess, 'Popen', side_effect=lambda argv, **options: launches.append(argv)):
                return self.real_start_drain(ident, script)

        self.start_drain.side_effect = start_drain
        child = f'import pathlib; pathlib.Path({str(sibling)!r}).write_text("CHANGED = True\\n")'
        with mock.patch.object(delegate_env, '__file__', str(source / 'delegate_env.py')):
            self.assertEqual(self.run_wrapper(child), 0)
        self.assertEqual(sibling.read_text(), 'CHANGED = True\n')
        (argv,) = launches
        self.assertEqual((argv[:2], argv[3:]), ([sys.executable, '-I'], [DISPATCH]))
        copy = Path(argv[2]).parent
        self.assertEqual(copy.parent, self.ledger.parent / 'state')
        self.assertTrue(copy.name.startswith('drain-'))
        self.assertEqual(stat.S_IMODE(copy.stat().st_mode), 0o700)
        self.assertEqual(sorted(path.name for path in copy.iterdir()), ['data_root.py', 'event_drain.py', 'ledger.py'])
        self.assertEqual(copy.joinpath('ledger.py').read_text(), 'ORIGINAL = True\n')
        self.assertEqual({stat.S_IMODE(path.stat().st_mode) for path in copy.iterdir()}, {0o600})

    def test_no_copy_survives_inside_a_folder_the_sandboxed_run_may_write(self):
        # With the shared sandbox, a copy that the run's actual policy lets it write is dropped: no drain starts.
        state = self.ledger.parent / 'state'
        sandbox = types.SimpleNamespace(policy={'filesystem': {'allowWrite': [str(state)]}})
        with mock.patch.dict(os.environ, self.source, clear=True):
            self.assertIsNone(delegate_env.stage_event_drain(sandbox))
            self.assertEqual(list(state.glob('drain-*')), [])
            with mock.patch.object(subprocess, 'Popen') as popen:
                self.assertFalse(self.real_start_drain(DISPATCH, None))
                popen.assert_not_called()

    def test_a_drain_start_failure_preserves_the_child_status_and_output(self):
        # Independent of the working folder: run from the repository root, the launch is still attempted once.
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(ROOT)
        self.start_drain.side_effect = self.real_start_drain

        def child(*args, **options):
            print('child stdout')
            print('child stderr', file=sys.stderr)
            return 7

        with mock.patch.object(subprocess, 'call', side_effect=child), \
                mock.patch.object(subprocess, 'Popen', side_effect=OSError('unavailable')) as spawn, \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            before = time.monotonic()
            self.assertEqual(self.run_wrapper('pass'), 7)
            self.assertLess(time.monotonic() - before, 5)
        spawn.assert_called_once()
        self.assertEqual((out.getvalue(), err.getvalue()), ('child stdout\n', 'child stderr\n'))
        self.assertEqual(self.lines()[-1]['exit'], 7)
        self.assertEqual(list((self.ledger.parent / 'state').glob('drain-*')), [])  # the unused copy is removed

    def test_the_child_gets_a_closed_stdin_even_when_the_callers_stays_open(self):
        # `codex exec` appends piped stdin to its prompt and waits for EOF; an open pipe hung runs for hours.
        child = ('import os, select, sys; ready = select.select([0], [], [], 3)[0]; '
                 'sys.exit(0 if ready and os.read(0, 1) == b"" else 7)')
        read_end, write_end = os.pipe()
        saved = os.dup(0)
        try:
            os.dup2(read_end, 0)
            code = self.run_wrapper(child)
        finally:
            os.dup2(saved, 0)
            for fd in (saved, read_end, write_end):
                os.close(fd)
        self.assertEqual(code, 0)

    def test_only_an_antigravity_child_reads_a_brief_file_from_stdin(self):
        # The `agybird` runner takes its brief from stdin and stops without one.
        brief = self.home / 'brief.md'
        brief.write_text('brief')
        child = 'import sys; sys.exit(0 if sys.stdin.read() == "brief" else 7)'
        saved = os.dup(0)
        try:
            for family, code in (('antigravity', 0), ('codex', 7)):
                with self.subTest(family), open(brief) as file:
                    os.dup2(file.fileno(), 0)
                    self.assertEqual(self.run_wrapper(child, family=family), code)
            read_end, write_end = os.pipe()
            os.dup2(read_end, 0)
            os.close(read_end)
            try:
                self.write_starts()  # a fresh fixture for the pipe case
                self.assertEqual(self.run_wrapper(child, family='antigravity'), 7)  # an open pipe stays closed
            finally:
                os.close(write_end)
        finally:
            os.dup2(saved, 0)
            os.close(saved)

    def test_a_signal_terminated_child_records_its_negative_code(self):
        code = self.run_wrapper('import os, signal; os.kill(os.getpid(), signal.SIGTERM)')
        self.assertEqual(code, 1)  # the wrapper's own status is unchanged by this feature
        self.assertEqual(self.lines()[-1]['exit'], -15)

    def test_hard_cap_handles_kill_permission_error_only_if_the_leader_exited(self):
        for exited in (True, False):
            with self.subTest(leader_exited=exited):
                self.write_starts()
                child = mock.Mock(pid=1234)
                child.poll.side_effect = [None, None, -signal.SIGTERM if exited else None]
                child.wait.return_value = -signal.SIGTERM
                clock = mock.Mock()
                clock.monotonic.side_effect = [0, 60]

                def send(group, number):
                    if number == signal.SIGKILL:
                        clock.sleep.assert_called_once_with(10)
                        self.assertEqual(child.poll.call_count, 2)
                        child.wait.assert_not_called()
                        raise PermissionError

                stderr = io.StringIO()
                with mock.patch.object(delegate_env, 'time', clock), \
                        mock.patch.object(subprocess, 'Popen', side_effect=[child, OSError]), \
                        mock.patch.object(os, 'getpgid', return_value=child.pid), \
                        mock.patch.object(os, 'killpg', side_effect=send) as killpg, \
                        contextlib.redirect_stderr(stderr):
                    code = self.run_wrapper('pass', options=('--hard-cap-minutes', '1'))
                self.assertEqual(killpg.call_args_list, [mock.call(child.pid, signal.SIGTERM),
                                                        mock.call(child.pid, signal.SIGKILL)])
                ended = [line for line in self.lines() if line['event'] == 'ended']
                if exited:
                    self.assertEqual((code, stderr.getvalue()), (124, ''))
                    child.wait.assert_called_once_with()
                    self.assertEqual([(line['id'], line['exit']) for line in ended], [(DISPATCH, 'hard_cap')])
                else:
                    self.assertEqual(code, 125)
                    self.assertEqual(ended, [])

    def guarded_run(self, load, rows, *, config='- Load guard: on\n', ends_at=None, exits_on_term=False):
        self.write_starts()  # each load scenario exercises a separate dispatch
        (self.ledger.parent / 'host.md').write_text('## Heavy jobs\n' + config)
        now, calls, signals, child, launches = 0, [], [], None, []
        popen, killpg = subprocess.Popen, os.killpg

        def spawn(argv, **kwargs):
            nonlocal child
            launches.append(kwargs.get('start_new_session', False))
            child = popen(argv, **kwargs, stdout=subprocess.PIPE)
            wait_child = child.wait
            self.addCleanup(child.stdout.close)
            self.addCleanup(wait_child, 3)
            self.addCleanup(child.kill)
            self.assertTrue(select.select([child.stdout], [], [], 3)[0])
            self.assertEqual(child.stdout.readline(), b'ready\n')

            def wait(timeout=None):
                nonlocal now
                if timeout is not None:
                    now += timeout
                    if ends_at is None or now < ends_at:
                        raise subprocess.TimeoutExpired(argv, timeout)
                if not signals:
                    child.kill()  # stand in for the child finishing independently
                return wait_child(3)

            child.wait = wait
            return child

        def ps(*args, **kwargs):
            calls.append(now)
            if isinstance(rows, Exception):
                raise rows
            return rows(child.pid, now)

        def send(group, number):
            signals.append((now, group, number))
            self.assertEqual(group, child.pid)
            return killpg(group, number)

        def grace(seconds):
            nonlocal now
            now += seconds
            if exits_on_term:
                # The real child exited, but waiting here would free its group id for reuse.
                self.assertTrue(select.select([child.stdout], [], [], 3)[0])
                self.assertEqual(child.stdout.read(1), b'')
                self.assertIsNone(child.returncode)

        clock = mock.Mock(monotonic=lambda: now, sleep=grace)
        samples = []

        def read_load():
            samples.append(now)
            return load(now), 0, 0

        policy = '' if exits_on_term else 'signal.signal(signal.SIGTERM, signal.SIG_IGN); '
        program = 'import signal, time; ' + policy + 'print("ready", flush=True); time.sleep(30)'
        with mock.patch.object(delegate_env, 'time', clock, create=True), \
                mock.patch.object(os, 'getloadavg', side_effect=read_load), \
                mock.patch.object(os, 'cpu_count', return_value=2) as cores, \
                mock.patch.object(agent_processes, 'resolve_ps', return_value='/usr/bin/ps'), \
                mock.patch.object(agent_processes, '_run', side_effect=ps), \
                mock.patch.object(subprocess, 'Popen', side_effect=spawn), \
                mock.patch.object(os, 'killpg', side_effect=send):
            code = self.run_wrapper(program)
        return code, samples, calls, signals, child.pid, launches, cores.call_count

    def test_load_guard_waits_for_sustained_load_and_records_its_exit(self):
        # A reading equal to the limit resets the window. The group's two rows win only when summed.
        rows = lambda pid, _: f'{pid} 45.0 S\n{pid} 45.0 R\n1 60.0 S\n'.encode()
        code, samples, calls, signals, pid, launches, cores = self.guarded_run(
            lambda now: 8 if now == 15 else 9, rows)
        self.assertEqual(self.read_ended()[DISPATCH]['exit'], 'load_guard')
        self.assertEqual((code, samples, calls, signals, launches, cores), (
            1, list(range(0, 211, 15)), [210, 220],
            [(210, pid, signal.SIGTERM), (220, pid, signal.SIGKILL)], [True], 1))

    def test_load_guard_leaves_the_child_alone_when_another_group_wins_or_ps_fails(self):
        for rows in (lambda pid, _: f'{pid} 60.0 R\n1 35.0 S\n1 35.0 R\n'.encode(), TimeoutError()):
            with self.subTest(rows=type(rows).__name__):
                _, samples, calls, signals, _, launches, cores = self.guarded_run(
                    lambda _: 4, rows, config='- Load guard: on\n- Load guard limit: 3\n- Load guard minutes: 1\n',
                    ends_at=75)
                self.assertEqual((samples, calls, signals, launches, cores),
                                 ([0, 15, 30, 45, 60], [60], [], [True], 1))
                self.assertEqual(self.lines()[-1]['exit'], -signal.SIGKILL)

    def test_load_guard_off_takes_the_existing_launch_path(self):
        for config, disabled in (('', False), ('- Load guard: on\n', True),
                                 ('## Other\n- Load guard: on\n', False),
                                 ('```md\n- Load guard: on\n```\n', False),
                                 ('<!--\n- Load guard: on\n-->\n', False)):
            with self.subTest(config=config, disabled=disabled):
                if disabled:
                    self.source['FNL_LOAD_GUARD'] = 'off'
                else:
                    self.source.pop('FNL_LOAD_GUARD', None)
                _, samples, calls, signals, _, launches, cores = self.guarded_run(lambda _: 999, TimeoutError(), config=config)
                self.assertEqual((samples, calls, signals, launches, cores), ([], [], [], [False], 0))

    def test_invalid_load_guard_overrides_take_the_existing_launch_path(self):
        for extra in ('- Load guard limit: 0\n', '- Load guard limit: -2\n', '- Load guard limit: nan\n',
                      '- Load guard limit: inf\n', '- Load guard limit: 1e400\n', '- Load guard limit: high\n',
                      '- Load guard limit:\n', '- Load guard minutes: 0\n', '- Load guard minutes: -1\n',
                      '- Load guard minutes: nan\n', '- Load guard minutes: soon\n',
                      '- Load guard limit: 3\n- Load guard limit: 4\n', '- Load guard: on\n',
                      '- Load guard: off\n'):
            with self.subTest(extra=extra):
                _, samples, calls, signals, _, launches, cores = self.guarded_run(
                    lambda _: 999, TimeoutError(), config='- Load guard: on\n' + extra)
                self.assertEqual((samples, calls, signals, launches, cores), ([], [], [], [False], 0))

    def test_load_guard_leaves_the_child_alone_under_a_non_default_sigchld(self):
        # A handler the caller installed may reap the child; the guard must then never signal its group.
        previous = signal.signal(signal.SIGCHLD, lambda *_: None)
        self.addCleanup(signal.signal, signal.SIGCHLD, previous)
        _, samples, calls, signals, _, launches, cores = self.guarded_run(lambda _: 999, TimeoutError())
        self.assertEqual((samples, calls, signals, launches, cores), ([], [], [], [True], 0))
        self.assertEqual(self.lines()[-1]['exit'], -signal.SIGKILL)

    @unittest.skipUnless(Path('/usr/bin/perl').is_file(), 'requires the Perl hard-cap wrapper')
    def test_load_guard_leaves_the_hard_cap_in_effect(self):
        (self.ledger.parent / 'host.md').write_text('## Heavy jobs\n- Load guard: on\n')
        with mock.patch.object(os, 'getloadavg', return_value=(0, 0, 0)) as load:
            code = self.run_wrapper('import time; time.sleep(3)', prefix=('/usr/bin/perl', '-e', 'alarm 1; exec @ARGV'))
        self.assertEqual((code, self.lines()[-1]['exit']), (1, -signal.SIGALRM))
        load.assert_called_once()

    def test_load_guard_does_not_escalate_after_the_group_exits(self):
        bystander = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(30)'],
                                     env={}, start_new_session=True)
        try:
            def rows(pid, now):
                other = f'{bystander.pid} 30.0 S\n'
                return (other + (f'{pid} 50.0 R\n' if now == 180 else f'{pid} 0.0 Z\n')).encode()

            _, _, calls, signals, pid, _, _ = self.guarded_run(lambda _: 9, rows, exits_on_term=True)
            self.assertEqual((calls, signals), ([180, 190], [(180, pid, signal.SIGTERM)]))
            self.assertIsNone(bystander.poll())
            self.assertEqual(self.lines()[-1]['exit'], 'load_guard')
        finally:
            bystander.terminate()
            bystander.wait(timeout=3)

    def test_nothing_is_written_for_a_missing_or_malformed_id(self):
        before = self.ledger.read_bytes()
        for dispatch in (None, '', 'synthetic', 'd20261112-101500-ABCD', DISPATCH + 'x', 'bad id; rm',
                         DISPATCH + '\n'):
            with self.subTest(dispatch=dispatch):
                self.assertEqual(self.run_wrapper('import sys; sys.exit(2)', dispatch), 125)
                self.assertEqual(self.ledger.read_bytes(), before)
        self.start_drain.assert_not_called()

    def test_no_drain_without_a_dispatch_id_even_if_a_child_exits(self):
        before = self.ledger.read_bytes()
        with mock.patch.object(delegate_env, 'validate_dispatch', return_value=(contextlib.ExitStack(), {})):
            self.assertEqual(self.run_wrapper('import sys; sys.exit(2)', dispatch=None), 2)
        self.start_drain.assert_not_called()
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_nothing_is_written_without_a_ledger(self):
        self.ledger.unlink()
        self.assertEqual(self.run_wrapper('import sys; sys.exit(4)'), 125)
        self.assertFalse(self.ledger.exists())

    def test_a_failed_ledger_write_never_changes_the_exit_status(self):
        errors = (OSError('synthetic'), ValueError('unsafe ledger'), RuntimeError('synthetic'))
        for index, error in enumerate(errors):
            dispatch = f'd20261112-101500-{index:04x}'
            self.starts['codex']['id'] = dispatch
            self.write_starts()
            before = self.ledger.read_bytes()
            with self.subTest(error=type(error).__name__), \
                    mock.patch.object(away_lease, 'append_ledger', side_effect=error):
                self.assertEqual(self.run_wrapper('import sys; sys.exit(5)', dispatch), 5)
                self.assertEqual(self.run_wrapper('pass', dispatch), 125)
                self.assertEqual(self.ledger.read_bytes(), before)
        self.starts['codex']['id'] = DISPATCH
        self.write_starts()
        before = self.ledger.read_bytes()
        self.ledger.chmod(0o644 | 0o020)  # group-writable: the safe append refuses it
        self.assertEqual(self.run_wrapper('import sys; sys.exit(6)'), 125)
        self.ledger.chmod(0o600)
        self.assertEqual(self.ledger.read_bytes(), before)
        self.start_drain.assert_not_called()

    def read_ended(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('wrapper_ledger', ROOT / 'skills/delegate/scripts/ledger.py')
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        ended = {}
        _, finishes = ledger.load(ended)
        self.assertEqual(finishes, {})
        return ended

    def test_ledger_and_reminder_recognize_a_hard_cap_exit(self):
        from open_dispatch_nudge import due_ids
        self.starts['codex']['coord_session'] = 'synthetic-session'
        self.write_starts()
        event = dict(event='ended', id=DISPATCH, ts='2026-12-08T01:00:00+00:00', exit='hard_cap')
        with self.ledger.open('a') as stream:
            stream.write(json.dumps(event) + '\n')
        self.assertEqual(due_ids(self.ledger.read_bytes(), 'synthetic-session', 0), [DISPATCH])
        self.assertEqual(self.read_ended()[DISPATCH], event)

    def test_ledger_reads_the_ended_line_as_open_not_finished(self):
        self.run_wrapper('import sys; sys.exit(7)')
        self.assertEqual(self.read_ended()[DISPATCH]['exit'], 7)



@unittest.skipUnless(Path('/bin/zsh').exists(), 'zsh is required')
class FunctionDispatchEnvironmentTest(unittest.TestCase):
    """A shell-function command behind delegate_env.py gets only approved names (names only, no values)."""

    def run_function(self, host_text):
        import subprocess
        import sys
        sys.path.insert(0, str(ROOT / 'scripts'))
        import delegate_env
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            (home / '.zshrc').write_text('claudetest() { if (( ${+LEVELS_SYNTH_NAME} )); then print -r -- "state:set"; else print -r -- "state:unset"; fi; }\n')
            with mock.patch.dict(os.environ, {'HOME': str(home), 'LEVELS_SYNTH_NAME': 'x', 'PATH': '/usr/bin:/bin'}, clear=True):
                env = delegate_env.environment('claude', host_text=host_text)
            self.assertNotIn('ZDOTDIR', env)
            result = subprocess.run(['/bin/zsh', '-ic', 'claudetest'], env=env, capture_output=True, text=True, timeout=30)
        return [line for line in result.stdout.splitlines() if line.startswith('state:')]

    def test_a_name_that_is_not_approved_does_not_reach_the_function(self):
        self.assertEqual(self.run_function('## Delegate environment\n- claude: none\n'), ['state:unset'])

    def test_legacy_shell_function_keeps_the_wrapper_and_permission_flow(self):
        text = (ROOT / 'skills/delegate/references/agents/claude-code.md').read_text()
        line = next(l for l in text.splitlines() if 'Declared Claude Code commands' in l)
        self.assertIn('shell function keeps its inherited-id wrapper and its own permission flow', line)

    def test_an_approved_name_reaches_the_function(self):
        self.assertEqual(self.run_function('## Delegate environment\n- claude: LEVELS_SYNTH_NAME\n'), ['state:set'])


class GatewayDispatchDocumentationTest(unittest.TestCase):
    def test_documented_gateway_argv_passes_the_wrapper_program_check(self):
        text = (ROOT / 'skills/delegate/references/agents/claude-code.md').read_text()
        gateway = next(line for line in text.splitlines() if line.startswith('- **Gateway'))
        recipe, = re.findall(r'`([^`]+ --model MODEL [^`]+)`', gateway)
        argv = shlex.split(recipe)
        program = '/synthetic/bin/claude'
        with mock.patch.object(quota_probe, 'checked_program', return_value=(program, [program])) as lookup:
            self.assertEqual(delegate_env.check_dispatch_program('claude', argv), (program, [program]))
        lookup.assert_called_once_with('claude')
        self.assertIn('`--claude-config-dir <folder>`', gateway)
        self.assertEqual(argv, ['claude', '--model', 'MODEL', '--effort', 'EFFORT', '-p', '{brief}'])


if __name__ == '__main__':
    unittest.main()


class AfkHooksOffInChildrenTest(unittest.TestCase):
    """A headless Claude child never answers the afk stop or permission hook (owner decision, 19/11/2026)."""

    def test_claude_children_switch_both_afk_hooks_off_and_others_get_nothing_new(self):
        import sys
        sys.path.insert(0, str(ROOT / 'scripts'))
        import delegate_env
        with mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin', 'FNL_AFK_STOP': 'on'}, clear=True):
            claude = delegate_env.environment('claude', host_text='')
            codex = delegate_env.environment('codex', host_text='')
        self.assertEqual((claude['FNL_AFK_STOP'], claude['FNL_AFK_PERMIT'], claude['FNL_PROOF_NUDGE']), ('off', 'off', 'off'))
        self.assertNotIn('FNL_AFK_PERMIT', codex)


class CodexHomeTest(unittest.TestCase):
    """`--codex-home` selects an extra Codex install, as `--claude-config-dir` does for Claude (codex-installs.md AC3)."""

    def setUp(self):
        import sys
        import tempfile
        sys.path.insert(0, str(ROOT / 'scripts'))
        import delegate_env
        self.de = delegate_env
        self.home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(__import__('shutil').rmtree, self.home)
        self.home.chmod(0o700)
        # Trusted scratch (as in test_run_env): the system temporary ancestors may be shared-writable.
        ancestors = {(p.stat().st_dev, p.stat().st_ino) for p in self.home.parents}
        original = os.fstat
        def trusted_scratch(fd):
            info = original(fd)
            if (info.st_dev, info.st_ino) in ancestors:
                fields = list(info)
                fields[0] &= ~0o022
                return os.stat_result(fields)
            return info
        patch = mock.patch.object(os, 'fstat', side_effect=trusted_scratch)
        patch.start()
        self.addCleanup(patch.stop)

    def test_codex_home_is_set_only_for_the_codex_family(self):
        with mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin', 'CODEX_HOME': '/elsewhere'}, clear=True):
            env = self.de.environment('codex', host_text='', codex_home=str(self.home))
            plain = self.de.environment('codex', host_text='')
            with self.assertRaises(ValueError):
                self.de.environment('claude', host_text='', codex_home=str(self.home))
            with self.assertRaises(ValueError):
                self.de.environment('codex', host_text='', config_dir=str(self.home))
        self.assertEqual(env['CODEX_HOME'], str(self.home))
        self.assertNotIn('CODEX_HOME', plain)

    def test_a_relative_or_shared_codex_home_is_refused(self):
        shared = self.home / 'shared'
        shared.mkdir(mode=0o777)
        shared.chmod(0o777)
        with mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}, clear=True):
            for value in ('relative/home', str(shared)):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    self.de.environment('codex', host_text='', codex_home=value)

    def test_a_legacy_state_dir_row_is_skipped_and_spares_other_rows(self):
        host = '## Delegate environment\n- claude: FNL_STATE_DIR\n- codex: SYNTHETIC_FLAG\n'
        source = {'PATH': '/usr/bin:/bin', 'FNL_STATE_DIR': '/synthetic/state', 'SYNTHETIC_FLAG': '1'}
        claude = self.de.environment('claude', source=source, host_text=host)
        codex = self.de.environment('codex', source=source, host_text=host)
        for env in (claude, codex):
            self.assertNotIn('FNL_STATE_DIR', env)
            self.assertEqual(env['FNL_METRICS'], 'off')
        self.assertEqual(codex['SYNTHETIC_FLAG'], '1')
        self.assertNotIn('SYNTHETIC_FLAG', claude)
        self.assertEqual(self.de.names_from_host(host, 'claude'), [])

    def test_codex_home_cannot_be_an_approved_pass_through_name(self):
        with self.assertRaises(ValueError):
            self.de.names_from_host('## Delegate environment\n- claude: CODEX_HOME\n', 'claude')

    def test_a_legacy_codex_home_row_migrates_and_spares_other_families(self):
        host = '## Delegate environment\n- codex: CODEX_HOME; approved: yes\n- claude: none\n'
        for family in ('claude', 'codex', 'antigravity'):
            self.assertEqual(self.de.names_from_host(host, family), [])
        shared = self.home / 'shared'
        shared.mkdir(mode=0o777)
        shared.chmod(0o777)
        with mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin', 'CODEX_HOME': str(self.home)}, clear=True):
            self.assertEqual(self.de.environment('codex', host_text=host)['CODEX_HOME'], str(self.home))
            self.assertNotIn('CODEX_HOME', self.de.environment('claude', host_text=host))
            self.assertNotIn('CODEX_HOME', self.de.environment('codex', host_text=''))
            os.environ['CODEX_HOME'] = str(shared)
            with self.assertRaises(ValueError):
                self.de.environment('codex', host_text=host)

    def test_an_inactive_or_conflicting_legacy_row_selects_nothing(self):
        inactive = ('<!-- ## Delegate environment\n- codex: CODEX_HOME -->\n'
                    '## Delegate environment\n- claude: none\n\n## Other\n- codex: CODEX_HOME\n')
        with mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin', 'CODEX_HOME': str(self.home)}, clear=True):
            self.assertNotIn('CODEX_HOME', self.de.environment('codex', host_text=inactive))
            self.assertNotIn('CODEX_HOME', self.de.environment('codex', host_text='- codex: CODEX_HOME\n'))
            crlf = '## Delegate environment\r\n- codex: CODEX_HOME\r\n'
            self.assertEqual(self.de.environment('codex', host_text=crlf)['CODEX_HOME'], str(self.home))
        fenced = ('# Host\n\n```markdown\n## Delegate environment\n- codex: CODEX_HOME; approved: yes\n```\n\n'
                  '## Other\nkeep\n')
        with mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin', 'CODEX_HOME': str(self.home)}, clear=True):
            self.assertNotIn('CODEX_HOME', self.de.environment('codex', host_text=fenced))
            self.assertEqual(self.de.parse_section(fenced, 'codex'), ([], False))
            real = fenced + '\n## Delegate environment\n- codex: CODEX_HOME\n'
            self.assertEqual(self.de.parse_section(real, 'codex'), ([], True))
        for conflict in ('- codex: CODEX_HOME\n- codex: CODEX_HOME\n', '- codex: none\n- codex: CODEX_HOME\n',
                         '- codex: CODEX_HOME\n- codex: none\n'):
            with self.subTest(conflict=conflict), self.assertRaises(ValueError):
                self.de.parse_section('## Delegate environment\n' + conflict, 'claude')
