"""The self-test before a wrapped Claude Code run (docs/specs/sandbox-reliability.md, part B), with a fake `claude`."""
import contextlib
import json
import os
from pathlib import Path
import signal
import stat
import sys
import time
import unittest
from unittest import mock

from tests import test_shared_sandbox as shared

import sandbox_policy as sp
import sandbox_self_test as st
import delegate_env
import log_scan
import quota_probe as qp

MARK = 'synthetic-output-mark'
OK = {'type': 'result', 'is_error': False, 'result': MARK}
LOGIN = {'type': 'result', 'is_error': True,
         'result': 'API Error: 401 OAuth access token has expired ' + MARK}
OTHER = {'type': 'result', 'is_error': True, 'result': MARK + ' API Error: 529 Overloaded'}

# Each model call takes the next reply; the run itself (`a brief`) ends with exit 3.
FAKE_CLAUDE = '''#!{python}
import json, os, sys
here = {here!r}
args = sys.argv[1:]
inside = 'CLAUDE_CODE_TMPDIR' in os.environ
if args == ['--version']:
    kind = 'version'
elif any(word.startswith('a brief') for word in args):
    kind = 'run'
else:
    kind = 'call'
with open(here + '/claude.jsonl', 'a') as stream:
    stream.write(json.dumps(dict(kind=kind, inside=inside, args=args, files=os.listdir('.'), cwd=os.getcwd())) + '\\n')
if kind == 'version':
    print(open(here + '/claude-version').read())
elif kind == 'run':
    path = here + '/runs.json'
    if os.path.exists(path):
        replies = json.load(open(path))
        json.dump(replies[1:], open(path, 'w'))
        code, reply = replies[0]
        print(json.dumps(reply))
        open('progress.txt', 'a').close()
        raise SystemExit(code)
    raise SystemExit(3)
else:
    replies = json.load(open(here + '/replies.json'))
    json.dump(replies[1:], open(here + '/replies.json', 'w'))
    reply = replies[0]
    print(reply if isinstance(reply, str) else json.dumps(reply))
    raise SystemExit(1 if 'error' in str(reply).lower() else 0)
'''


class SelfTestTest(shared.SandboxFixture):
    SELF_TEST = True

    def setUp(self):
        super().setUp()
        self.claude = str(self.bin / 'claude')
        self.script(self.bin / 'claude', FAKE_CLAUDE)
        self.version('2.1.400')
        self.config()
        self.state = self.root / 'state/sandbox-self-test'

    def version(self, text):
        (self.base / 'claude-version').write_text(f'{text} (Claude Code)')

    def start(self, *replies, options=(), command=None):
        """The wrapper's result and the model calls this run made, as inside (True) or outside (False)."""
        (self.base / 'replies.json').write_text(json.dumps(replies))
        before = len(self.rows('claude'))
        code, line = self.run_wrapper(*(command or (self.claude, '-p', 'a brief')), family='claude', options=options)
        self.assertEqual(json.loads((self.base / 'replies.json').read_text()), [], 'every reply was used')
        self.new = self.rows('claude')[before:]
        return code, line, [row['inside'] for row in self.new if row['kind'] == 'call']

    def assert_starts(self, calls, *replies, **options):
        self.assertEqual(self.start(*replies, **options), (3, shared.PROJECT_SETTINGS_NOTICE, calls))
        self.assertEqual([row['inside'] for row in self.new if row['kind'] == 'run'], [True])
        self.assert_clean()

    def assert_refuses(self, cause, calls, *replies):
        self.assertEqual(self.start(*replies), (125, sp.refusal(cause) + '\n', calls))
        self.assertEqual([row for row in self.new if row['kind'] == 'run'], [])
        self.assert_clean()
        # The refusal ends the dispatch with its cause (docs/specs/ledger-evidence.md part B); the next try is a new start.
        *before, last = self.ledger.read_text().splitlines()
        ended = json.loads(last)
        self.assertEqual((ended['event'], ended['exit'], ended['cause']),
                         ('ended', 125, 'login' if cause == st.LOGIN else 'sandbox'))
        self.ledger.write_text(''.join(line + '\n' for line in before))

    def record(self):
        path, = self.state.glob('*.json')
        return path

    def test_each_start_checks_inside_even_after_a_pass(self):
        for _ in range(2):
            self.assert_starts([True], OK)
            self.assertEqual([(row['kind'], row['inside']) for row in self.new],
                             [('version', True), ('call', True), ('run', True)])
        self.assertEqual(json.loads(self.ledger.read_text().splitlines()[-1])['exit'], 3)

    def test_a_login_error_on_the_next_start_renews_once_and_checks_again(self):
        self.assert_starts([True], OK)
        self.assert_starts([True, False, True], LOGIN, OK, OK)
        self.assertEqual([row['kind'] for row in self.new], ['version', 'call', 'call', 'call', 'run'])

    def run_with_log(self, replies, *, budget=(), cap=(), output=('--output-format', 'json'), wrapped=True):
        if not wrapped:
            self.config(state='off')
        logs = self.main / '.finolabs/logs'
        start = {'event': 'start', 'id': shared.DISPATCH, 'agent': 'claude', 'model': 'synthetic-model',
                 'slug': 'synthetic-task', 'log_stem': log_scan.run_log_folder_key(logs)}
        self.ledger.write_text(json.dumps(start) + '\n')
        path = logs / (shared.DISPATCH + '-synthetic-task.json')
        path.unlink(missing_ok=True)
        path.with_suffix('.err').unlink(missing_ok=True)
        (self.base / 'runs.json').write_text(json.dumps(replies))
        (self.base / 'replies.json').write_text(json.dumps([OK, OK]))
        before = len(self.rows('claude'))
        spawn = delegate_env.subprocess.Popen

        def launch(argv, *args, **kwargs):
            if argv[0] == '/usr/bin/caffeinate':
                return mock.Mock()
            return spawn(argv, *args, **kwargs)

        with mock.patch.object(delegate_env.load_guard_config, 'configuration', return_value=None), \
                mock.patch.object(delegate_env.subprocess, 'Popen', side_effect=launch):
            code, _ = self.run_wrapper(self.claude, '--model', start['model'], *output, *budget, '-p', 'a brief',
                                       family='claude', options=('--save-log',), supervision=cap, routed=True)
        rows = self.rows('claude')[before:]
        return code, rows, path, json.loads(self.ledger.read_text().splitlines()[-1])

    def test_an_expired_login_retries_in_the_same_checkout_with_remaining_budget(self):
        first = dict(LOGIN, result='login expired', api_error_status=401, total_cost_usd=0.25,
                     modelUsage={'first-model': {}})
        last = [dict(type='system'), dict(OK, modelUsage={'last-model': {}})]
        deadlines = []
        started = clock = time.monotonic()

        def watch(child, guard, deadline, *, preserve_pid=False):
            nonlocal clock
            if preserve_pid:
                st.exited(child.pid, None)
            else:
                child.wait()
            deadlines.append(deadline)
            clock += 10

        with mock.patch.object(delegate_env, 'watch_load', side_effect=watch), \
                mock.patch.object(delegate_env, 'time', mock.Mock(wraps=time, monotonic=lambda: clock)):
            code, rows, path, ended = self.run_with_log([(1, first), (0, last)], budget=('--max-budget-usd', '1'),
                                                       cap=('--hard-cap-minutes', '1'))
        self.assertEqual(deadlines, [started + 60, started + 60])
        self.assertEqual((code, ended['exit']), (0, 0))
        login = json.loads((self.state / 'default.login').read_text())
        self.assertEqual({**login, 'time': type(login['time'])}, {'install': 'default', 'time': float, 'passed': True})
        self.assertEqual([(row['kind'], row['inside']) for row in rows],
                         [('version', True), ('call', True), ('run', True), ('call', False), ('run', True)])
        one, two = [row for row in rows if row['kind'] == 'run']
        self.assertEqual(one['cwd'], two['cwd'])
        self.assertIn('progress.txt', two['files'])
        self.assertEqual(two['args'][:-1], [word if word != '1' else '0.75' for word in one['args'][:-1]])
        self.assertEqual(two['args'][-1].splitlines(), ['a brief',
                         'The earlier attempt was cut off. Continue the work from the files as they are.'])
        report = log_scan.scan(path)
        self.assertEqual(report['status'], 'no_findings')
        self.assertIn('first-model', report['text'])
        self.assertIn('last-model', report['text'])
        with mock.patch.object(sys, 'path', [str(shared.ROOT / 'skills/delegate/scripts'), *sys.path]):
            import ledger
            self.assertEqual(ledger.log_models({'agent': 'claude'}, report['text']), [('last-model', 'last-model')])

    def test_a_second_login_error_finishes_without_another_renewal(self):
        first = {'type': 'result', 'is_error': True, 'api_error_status': 401}
        code, rows, path, ended = self.run_with_log([(0, first), (7, LOGIN), (0, OK)])
        self.assertEqual((code, ended['exit']), (7, 7))
        self.assertEqual([row['inside'] for row in rows if row['kind'] == 'call'], [True, False])
        self.assertEqual(path.read_text().count('"type": "result"'), 2)

    def test_a_wrapper_signal_stops_the_attempt_and_preserves_its_log(self):
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signum=signum):
                body = f'''
    import signal, time
    def stopped(*args):
        print('group stopped', flush=True)
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stopped)
    print('partial output', flush=True)
    os.kill({os.getpid()}, {int(signum)})
    time.sleep(1)
    raise SystemExit(3)
'''
                self.script(self.bin / 'claude', FAKE_CLAUDE.replace("elif kind == 'run':", "elif kind == 'run':" + body))
                previous = mock.Mock()
                original = signal.signal(signum, previous)
                try:
                    with mock.patch.object(delegate_env, 'time', mock.Mock(wraps=time, sleep=lambda _: time.sleep(0.1))):
                        code, rows, path, ended = self.run_with_log([])
                    self.assertIs(signal.getsignal(signum), previous)
                finally:
                    signal.signal(signum, original)
                previous.assert_not_called()
                self.assertEqual((code, ended['exit']), (128 + signum, 128 + signum))
                self.assertEqual(path.read_text(), 'partial output\ngroup stopped\n')
                self.assertEqual([row['inside'] for row in rows if row['kind'] == 'call'], [True])

    def test_retry_stops_the_first_attempt_group_before_launch(self):
        worker = '''
from pathlib import Path
import signal, time
def stop(*args):
    Path('first-group-stopped').touch()
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
Path('first-group-ready').touch()
deadline = time.monotonic() + 5
while not Path('retry-started').exists() and time.monotonic() < deadline:
    time.sleep(0.01)
'''
        body = f'''
    from pathlib import Path
    import subprocess, time
    if Path('first-group-ready').exists():
        Path('retry-started').touch()
        if not Path('first-group-stopped').exists():
            raise SystemExit(9)
    else:
        subprocess.Popen([sys.executable, '-I', '-c', {worker!r}], env=dict())
        deadline = time.monotonic() + 3
        while not Path('first-group-ready').exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert Path('first-group-ready').exists()
'''
        self.script(self.bin / 'claude', FAKE_CLAUDE.replace("elif kind == 'run':", "elif kind == 'run':" + body))
        first = dict(LOGIN, api_error_status=401)
        with mock.patch.object(delegate_env, 'time', mock.Mock(wraps=time, sleep=lambda _: time.sleep(0.1))):
            code, rows, path, ended = self.run_with_log([(1, first), (0, OK)])
        self.assertEqual((code, ended['exit']), (0, 0))
        self.assertIn(log_scan.CLAUDE_RETRY_BOUNDARY, path.read_text())
        self.assertEqual([row['inside'] for row in rows if row['kind'] == 'run'], [True, True])

    def test_only_eligible_failed_results_retry(self):
        for code, result, budget, output, wrapped in (
                (0, dict(OK, result='API Error: 401. Run /login'), (), ('--output-format=json',), True),
                (1, LOGIN, ('--max-budget-usd=1',), ('--output-format=json',), True),
                (1, dict(LOGIN, total_cost_usd=0.5), ('--max-budget-usd', '0.5'), ('--output-format=json',), True),
                (143, LOGIN, (), ('--output-format=json',), True),
                (1, LOGIN, (), (), True),
                (1, LOGIN, (), ('--output-format=json',), False)):
            with self.subTest(code=code, budget=budget, output=output, wrapped=wrapped):
                returned, rows, path, ended = self.run_with_log([(code, result)], budget=budget, output=output,
                                                                wrapped=wrapped)
                self.assertEqual((returned, ended['exit']), (code, code))
                self.assertEqual([row['inside'] for row in rows if row['kind'] == 'call'], [True] if wrapped else [])
                self.assertEqual(json.loads(path.read_text()), result)

    def test_stops_and_elapsed_time_prevent_retry(self):
        for stop, exit_code in (('load_guard', 1), ('hard_cap', 124), (None, 3)):
            clock = 0

            def watch(child, guard, deadline, *, preserve_pid=False):
                nonlocal clock
                if preserve_pid:
                    st.exited(child.pid, None)
                else:
                    child.wait()
                clock = deadline
                return stop

            with self.subTest(stop=stop), mock.patch.object(delegate_env, 'watch_load', side_effect=watch), \
                    mock.patch.object(delegate_env, 'time', mock.Mock(wraps=time, monotonic=lambda: clock)):
                code, rows, path, ended = self.run_with_log([(3, LOGIN)], cap=('--hard-cap-minutes', '1'))
                self.assertEqual((code, ended['exit']), (exit_code, stop or 3))
                self.assertEqual([row['inside'] for row in rows if row['kind'] == 'call'], [True])
                self.assertEqual(json.loads(path.read_text()), LOGIN)

    def quota_installs(self, *labels):
        configs = {'default': self.home / '.claude'}
        for label in labels:
            configs[label] = self.home / ('.claude-' + label)
            configs[label].mkdir(mode=0o700)
        lines = ''.join(f'- Claude config: {label}: {path}\n' for label, path in configs.items())
        self.config(before='## Quota probe\n- Quota probe: on\n- Date: 2026-12-03\n- Agents: claude\n' + lines + '\n')

    def quota_backoffs(self):
        with qp.state_folder() as folder:
            return qp.read_json(folder, 'backoff.json')['claude']

    def test_only_the_checked_installs_shape_wait_ends_and_a_read_can_start(self):
        self.quota_installs('secondary', 'other')
        current = qp.timestamp('2026-11-05T09:00:00Z')
        later = qp.stamp(current + qp.timedelta(hours=2))
        attempted = qp.stamp(current - qp.timedelta(minutes=2))
        shape = {'error': 'shape', 'retry_after': later, 'last_renewal': attempted}
        initial = {'default': shape, 'secondary': shape, 'other': {'error': 'execution', 'retry_after': later}}
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, 'backoff.json', {'claude': initial})
            qp.write_json(folder, 'quota.json', {'claude': {'default': {
                'measured': qp.stamp(current - qp.timedelta(minutes=35)), 'source': 'claude-usage',
                'groups': [qp.group('session', '5h', .5, later)]}}})
        usage = (shared.ROOT / 'tests/fixtures/quota/claude-usage.json').read_bytes()
        with mock.patch.object(qp, 'now', return_value=current), \
                mock.patch.object(qp, 'ZoneInfo', return_value=qp.timezone(qp.timedelta(hours=7))), \
                mock.patch.object(qp, 'command', return_value=usage) as command:
            self.assert_refuses(st.OTHER, [True], OTHER)
            self.assertEqual(self.quota_backoffs(), initial)
            self.assertIn(': backoff;', qp.read_family('claude')[0])
            command.assert_not_called()
            self.assert_starts([True], OK)
            self.assertEqual(self.quota_backoffs(), {**initial, 'default': {**shape, 'retry_after': qp.stamp(current)}})
            lines = qp.read_family('claude', max_age_minutes=120)
            self.assertTrue(any(line.startswith('Quota claude/default: read;') for line in lines), lines)
            self.assertEqual([call.args[2] for call in command.call_args_list], ['default'])

    def test_successful_run_renewal_ends_a_shape_wait_created_during_the_run(self):
        self.quota_installs()
        current = qp.now()
        later = qp.stamp(current + qp.timedelta(hours=2))
        waits = {'claude': {'default': {'error': 'shape', 'retry_after': later}}}
        watched = []

        def watch(child, guard, deadline, *, preserve_pid=False):
            if preserve_pid:
                st.exited(child.pid, None)
            else:
                child.wait()
            if not watched:
                with qp.state_folder(create=True) as folder:
                    qp.write_json(folder, 'backoff.json', waits)
            watched.append(deadline)

        with mock.patch.object(delegate_env, 'watch_load', side_effect=watch), \
                mock.patch.object(qp, 'now', return_value=current):
            code, rows, _, _ = self.run_with_log([(1, LOGIN), (0, OK)], cap=('--hard-cap-minutes', '1'))
        self.assertEqual(code, 0)
        self.assertEqual([row['inside'] for row in rows if row['kind'] == 'call'], [True, False])
        self.assertEqual(self.quota_backoffs()['default'], {'error': 'shape', 'retry_after': qp.stamp(current)})

    def test_passing_check_releases_legacy_shape_wait_and_refreshes_recent_cache(self):
        self.quota_installs()
        current = qp.timestamp('2026-11-05T09:00:00Z')
        later = qp.stamp(current + qp.timedelta(hours=4))
        with mock.patch.dict(os.environ, self.source, clear=True), \
                mock.patch.object(qp, 'now', return_value=current):
            with qp.state_folder(create=True) as folder:
                qp.write_json(folder, 'backoff.json', {'claude': {'default': {
                    'error': 'unverified', 'retry_after': later}}})
                qp.write_json(folder, 'quota.json', {'claude': {'default': {
                    'measured': qp.stamp(current - qp.timedelta(minutes=5)), 'source': 'claude-usage',
                    'groups': [qp.group('session', '5h', .5, later)]}}})
            usage = (shared.ROOT / 'tests/fixtures/quota/claude-usage.json').read_bytes()
            with mock.patch.object(qp, 'ZoneInfo', return_value=qp.timezone(qp.timedelta(hours=7))), \
                    mock.patch.object(qp, 'command', return_value=usage) as command:
                self.assertIn(': backoff;', qp.read_family('claude')[0])
                command.assert_not_called()
                self.assert_starts([True], OK)
                with self.subTest('expired wait'):
                    self.assertEqual(self.quota_backoffs()['default'],
                                     {'error': 'shape', 'retry_after': qp.stamp(current)})
                    self.assertIn('unknown: the last reading failed', qp.status_lines(display=True)[0])
                with self.subTest('next read'):
                    self.assertIn(': read;', qp.read_family('claude')[0])
                    command.assert_called_once()

    def test_shape_wait_release_leaves_other_backoffs_unchanged(self):
        self.quota_installs()
        current = qp.timestamp('2026-11-05T09:00:00Z')
        cases = [('claude', 'unverified', 29), ('claude', 'unverified', 30), ('codex', 'unverified', 240),
                 ('claude', 'prompt', 240), ('claude', 'timeout', 30), ('claude', 'no-limits', 7 * 24 * 60)]
        with mock.patch.dict(os.environ, self.source, clear=True), \
                mock.patch.object(qp, 'now', return_value=current):
            for family, error, minutes in cases:
                with self.subTest(family=family, error=error, minutes=minutes):
                    initial = {family: {'default': {
                        'error': error, 'retry_after': qp.stamp(current + qp.timedelta(minutes=minutes))}}}
                    with qp.state_folder(create=True) as folder:
                        qp.write_json(folder, 'backoff.json', initial)
                    qp.end_shape_wait('default', self.home / '.claude')
                    with qp.state_folder() as folder:
                        self.assertEqual(qp.read_json(folder, 'backoff.json'), initial)

    def test_a_login_error_that_stays_refuses_the_run(self):
        self.assert_refuses(st.LOGIN, [True, False, True], LOGIN, LOGIN, LOGIN)
        self.assertIs(json.loads(self.record().read_text())['passed'], False)
        self.assert_starts([True], OK)

    def test_another_error_after_the_renewal_names_the_self_test(self):
        self.assert_refuses(st.OTHER, [True, False, True], LOGIN, OK, OTHER)

    def test_another_error_never_calls_outside_the_sandbox(self):
        for reply in (OTHER, 'no json', {'type': 'result'}, [], {'type': 'result', 'is_error': True,
                      'result': 'request 401 took too long'}):
            with self.subTest(reply=reply):
                self.assert_refuses(st.OTHER, [True], reply)

    def test_login_errors_and_verbose_output_are_recognised(self):
        for text in ('Not logged in · Please run /login', 'Failed to authenticate. API Error: 401 {}',
                     'OAuth token revoked', '{"type":"authentication_error"}',
                     ' \tAPI Error:  invalid authentication credentials'):
            self.assertEqual(st.verdict(json.dumps(dict(LOGIN, result=text))), st.LOGIN, text)
        self.assertEqual(st.verdict(json.dumps(dict(OTHER, errors=['  API Error: login expired']))), st.LOGIN)
        self.assertEqual(st.verdict(json.dumps(dict(OTHER, api_error_status='401'))), st.LOGIN)
        self.assertIsNone(st.verdict(json.dumps([{'type': 'system'}, OK])))
        self.assertEqual(st.verdict(json.dumps([{'type': 'system'}, LOGIN])), st.LOGIN)
        self.assertEqual(st.verdict(None), st.OTHER)

    def test_an_error_that_mentions_login_does_not_renew_or_retry(self):
        failure = dict(OTHER, result='API Error: 529 while checking whether an OAuth token expired',
                       errors=['request failed, diagnostic suggests run /login'])
        code, rows, path, ended = self.run_with_log([(1, failure), (0, OK)])
        self.assertEqual((code, ended['exit']), (1, 1))
        self.assertEqual([row['inside'] for row in rows if row['kind'] == 'call'], [True])
        self.assertEqual(json.loads(path.read_text()), failure)

    def test_each_install_has_its_own_result(self):
        other = self.home / '.claude-alt'
        other.mkdir(mode=0o700)
        self.config(before='## Quota probe\n- Quota probe: on\n- Date: 2026-12-03\n- Agents: claude\n'
                           f'- Claude config: default: {self.home}/.claude\n- Claude config: alt: {other}\n\n')
        self.assert_starts([True], OK)
        self.assert_starts([True], OK, options=('--claude-config-dir', str(other)))
        self.assertEqual(sorted(path.name for path in self.state.glob('*.json')), ['alt.json', 'default.json'])

    def test_an_unusable_state_folder_still_checks_inside(self):
        self.assert_starts([True], OK)
        self.state.chmod(0o755)
        self.assert_starts([True], OK)
        self.assert_refuses(st.LOGIN, [True], LOGIN)

    def test_an_unreadable_program_version_still_records_the_check(self):
        self.version('unknown')
        self.assert_starts([True], OK)
        record = json.loads(self.record().read_text())
        self.assertIsNone(record['cli'])
        self.assertIs(record['passed'], True)

    def test_the_call_is_fixed_and_nothing_of_it_is_kept_or_printed(self):
        self.assert_starts([True, False, True], LOGIN, OK, OK)
        calls = [row for row in self.new if row['kind'] == 'call']
        self.assertEqual(calls[0]['args'], ['-p', 'Reply with OK.', '--model', 'haiku', '--output-format', 'json',
                                            '--max-turns', '1', '--no-session-persistence', '--tools=',
                                            '--strict-mcp-config', '--disable-slash-commands', '--settings',
                                            '{"sandbox":{"enabled":false},"disableAllHooks":true}'])
        for row in calls:
            self.assertEqual((row['args'], row['files']), (calls[0]['args'], []))
            self.assertFalse(Path(row['cwd']).exists())
            self.assertNotIn(self.worktree, (Path(row['cwd']), *Path(row['cwd']).parents))
        record = json.loads(self.record().read_text())
        self.assertEqual({**record, 'policy': len(record['policy']), 'time': type(record['time'])},
                         {'install': 'default', 'cli': '2.1.400', 'srt': shared.VERSION, 'policy': 64, 'time': float,
                          'passed': True})
        self.assertEqual((stat.S_IMODE(self.record().stat().st_mode), stat.S_IMODE(self.state.stat().st_mode)),
                         (0o600, 0o700))
        for path in (self.root / 'state').rglob('*'):
            if path.is_file():
                text = path.read_text()
                for word in (MARK, st.PROMPT, str(self.base)):
                    self.assertNotIn(word, text)

    def test_only_a_wrapped_claude_run_is_checked(self):
        with mock.patch.object(st, 'check') as check:
            self.run_wrapper(*self.codex())
            self.run_wrapper(str(self.bin / 'agy'), '-p', 'a brief', family='antigravity')
            self.config(state='off')
            self.run_wrapper(self.claude, '-p', 'a brief', family='claude')
            check.assert_not_called()
        self.assertEqual([row['kind'] for row in self.rows('claude')], ['run'])
        self.assertEqual(len(self.rows('agent')), 2)

    def test_a_program_a_run_could_have_written_never_starts_outside(self):
        planted = self.worktree / 'claude'
        self.script(planted, FAKE_CLAUDE)
        (self.base / 'replies.json').write_text(json.dumps([LOGIN]))
        code, line = self.run_wrapper(str(planted), '-p', 'a brief', family='claude')
        self.assertEqual((code, line), (125, sp.refusal(st.LOGIN) + '\n'))
        self.assertTrue(all(row['inside'] for row in self.rows('claude')))

    def test_the_program_is_found_behind_a_timer_and_a_shell_function(self):
        function = ['/bin/zsh', '-ic', 'claudealt "$@"', 'claudealt']
        for argv, words in (([self.claude, '-p', 'x'], [self.claude]),
                            (['timeout', '-k', '5', '60', 'claude', '-p', 'x', '--', 'y'], ['claude']),
                            (['perl', '-e', 'alarm 60; exec @ARGV', 'claude', '-p'], ['claude']),
                            ([*function, '-p', 'x'], function)):
            with self.subTest(argv=argv):
                self.assertEqual(st.launch_words(argv), words)

    def test_a_call_that_does_not_end_is_stopped_with_its_group(self):
        started = []
        popen = st.subprocess.Popen

        def spawn(*args, **kwargs):
            self.assertTrue(kwargs['start_new_session'])
            started.append(popen(*args, **kwargs))
            return started[-1]
        self.assertEqual(st.SECONDS, 60)
        with mock.patch.object(st, 'SECONDS', 0.2), mock.patch.object(st.subprocess, 'Popen', side_effect=spawn):
            self.assertIsNone(st.output([sys.executable, '-c', 'import time; time.sleep(30)'], {}, str(self.base)))
        self.assertEqual(started[0].returncode, -9)
        self.assertIsNone(st.output([str(self.base / 'absent')], {}, str(self.base)))

    def call(self, code, seconds=20):
        with mock.patch.object(st, 'SECONDS', seconds):
            return st.output([sys.executable, '-c', code], {}, str(self.base))

    def test_output_over_the_limit_is_a_failed_call_without_a_hang(self):
        write = 'import os\nfor _ in range(64): os.write(1, b"x" * 1024)\n'
        self.assertEqual(len(self.call(write) or b''), 64 * 1024)
        self.assertIsNone(self.call(write + 'os.write(1, b"x")'))
        started = time.monotonic()
        self.assertIsNone(self.call(write + 'os.write(1, b"x")\nimport time; time.sleep(30)', seconds=8))
        self.assertLess(time.monotonic() - started, 6)

    def test_a_group_whose_leader_already_exited_is_stopped(self):
        # The leader starts a child that outlives it, with stdout closed and with stdout still open.
        for stdout, seconds in (('subprocess.DEVNULL', 20), ('None', 2)):
            with self.subTest(stdout=stdout):
                note = self.base / 'child-pid'
                self.call('import subprocess, sys\n'
                          f'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout={stdout})\n'
                          f'open({str(note)!r}, "w").write(str(child.pid))', seconds)
                pid = int(note.read_text())
                self.addCleanup(self.stop, pid)
                deadline = time.monotonic() + 3
                while self.alive(pid) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(self.alive(pid), 'a process of the group still runs')

    def test_the_group_is_signalled_while_its_leader_is_unreaped(self):
        # A reaped leader's id may already belong to another process.
        started, states = [], []
        popen, killpg = st.subprocess.Popen, st.os.killpg

        def spawn(*args, **kwargs):
            started.append(popen(*args, **kwargs))
            return started[-1]

        def signalled(pid, number):
            states.append((pid == started[-1].pid, started[-1].returncode))
            return killpg(pid, number)
        with mock.patch.object(st.subprocess, 'Popen', side_effect=spawn), \
                mock.patch.object(st.os, 'killpg', side_effect=signalled):
            for code in ('print("done")', 'import os, time; os.close(1); time.sleep(0.3)', 'import time; time.sleep(30)'):
                with self.subTest(code=code):
                    self.call(code, seconds=1)
                    self.assertEqual(states.pop(), (True, None))
                    self.assertEqual(states, [])
                    self.assertIsNotNone(started[-1].returncode)  # reaped afterwards

    def test_a_leader_that_closed_its_output_may_finish_its_work(self):
        note = self.base / 'finished'
        late = f'import os, time; os.write(1, b"x"); os.close(1); time.sleep(0.5); open({str(note)!r}, "w").close()'
        self.assertEqual(self.call(late), b'x')
        self.assertTrue(note.exists())
        self.assertIsNone(self.call('import os, time; os.close(1); time.sleep(30)', seconds=0.5))

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    @staticmethod
    def stop(pid):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)

    def test_the_call_outside_never_runs_below_a_shared_temporary_folder(self):
        folders = []

        def output(argv, env, cwd):
            folders.append(Path(cwd))
            return json.dumps(LOGIN)
        sandbox = mock.Mock(prefix=[], writable=[])
        own = self.base / 'own'
        own.mkdir(mode=0o700)
        shared = self.base / 'shared'
        shared.mkdir()
        shared.chmod(0o1777)
        link = self.base / 'link'
        link.symlink_to(shared, target_is_directory=True)
        for outside, platform, parent in (({'TMPDIR': str(self.base)}, 'darwin', self.base), ({}, 'darwin', own),
                                          ({'TMPDIR': ''}, 'darwin', own), ({}, 'linux', None),
                                          ({'TMPDIR': str(shared)}, 'darwin', own),
                                          ({'TMPDIR': str(link)}, 'darwin', own),
                                          ({'TMPDIR': str(shared)}, 'linux', None)):
            with self.subTest(names=sorted(outside), platform=platform), \
                    mock.patch.object(st, 'output', side_effect=output), \
                    mock.patch.object(st.sandbox_policy, 'check_programs'), \
                    mock.patch.object(sys, 'platform', platform), \
                    mock.patch.object(os, 'confstr', return_value=str(own)), \
                    mock.patch.object(Path, 'mkdir', autospec=True) as made, mock.patch.object(st.shutil, 'rmtree'):
                folders.clear()
                self.assertEqual(st.attempt(sandbox, ['claude'], {}, outside, self.base, can_renew=True), (st.LOGIN, False))
                self.assertEqual([call.args[0].parent for call in made.call_args_list], [parent] if parent else [])
                self.assertEqual(len(folders), 3 if parent else 1)

    def test_temporary_folder_must_be_owned_by_the_user_and_not_group_writable(self):
        folder = self.base / 'temporary'
        folder.mkdir(mode=0o700)
        with mock.patch.object(os, 'confstr', return_value=str(self.base)), mock.patch.object(sys, 'platform', 'darwin'):
            with mock.patch.object(os, 'getuid', return_value=folder.stat().st_uid + 1):
                self.assertEqual(st.own_temporary({'TMPDIR': str(folder)}), self.base)
            folder.chmod(0o720)
            self.assertEqual(st.own_temporary({'TMPDIR': str(folder)}), self.base)


if __name__ == '__main__':
    unittest.main()
