"""The self-test before a wrapped Claude Code run (docs/specs/sandbox-reliability.md, part B), with a fake `claude`."""
import json
import os
from pathlib import Path
import stat
import sys
import unittest
from unittest import mock

from tests import test_shared_sandbox as shared

import sandbox_policy as sp
import sandbox_self_test as st

MARK = 'synthetic-output-mark'
OK = {'type': 'result', 'is_error': False, 'result': MARK}
LOGIN = {'type': 'result', 'is_error': True,
         'result': MARK + ' API Error: 401 OAuth access token has expired'}
OTHER = {'type': 'result', 'is_error': True, 'result': MARK + ' API Error: 529 Overloaded'}

# Each model call takes the next reply; the run itself (`a brief`) ends with exit 3.
FAKE_CLAUDE = '''#!{python}
import json, os, sys
here = {here!r}
args = sys.argv[1:]
inside = 'CLAUDE_CODE_TMPDIR' in os.environ
if args == ['--version']:
    kind = 'version'
elif 'a brief' in args:
    kind = 'run'
else:
    kind = 'call'
with open(here + '/claude.jsonl', 'a') as stream:
    stream.write(json.dumps(dict(kind=kind, inside=inside, args=args, files=os.listdir('.'), cwd=os.getcwd())) + '\\n')
if kind == 'version':
    print(open(here + '/claude-version').read())
elif kind == 'run':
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

    def record(self):
        path, = self.state.glob('*.json')
        return path

    def test_a_pass_starts_the_run_and_the_next_one_makes_no_call(self):
        self.assert_starts([True], OK)
        self.assert_starts([])
        self.assertEqual(json.loads(self.ledger.read_text().splitlines()[-1])['exit'], 3)

    def test_a_login_error_is_renewed_once_outside_and_checked_again(self):
        self.assert_starts([True, False, True], LOGIN, OK, OK)
        self.assert_starts([])

    def test_a_login_error_that_stays_refuses_the_run(self):
        self.assert_refuses(st.LOGIN, [True, False, True], LOGIN, LOGIN, LOGIN)
        self.assertEqual(len(self.ledger.read_text().splitlines()), 1)  # no `ended` line for a run that never started
        self.assertIs(json.loads(self.record().read_text())['passed'], False)
        self.assert_starts([True], OK)  # a failure is never reused, so a repaired login works at once

    def test_another_error_after_the_renewal_names_the_self_test(self):
        self.assert_refuses(st.OTHER, [True, False, True], LOGIN, OK, OTHER)

    def test_another_error_never_calls_outside_the_sandbox(self):
        for reply in (OTHER, 'no json', {'type': 'result'}, [], {'type': 'result', 'is_error': True,
                      'result': 'request 401 took too long'}):
            with self.subTest(reply=reply):
                self.assert_refuses(st.OTHER, [True], reply)

    def test_login_errors_and_verbose_output_are_recognised(self):
        for text in ('Not logged in · Please run /login', 'Failed to authenticate. API Error: 401 {}',
                     'OAuth token revoked', '{"type":"authentication_error"}'):
            self.assertEqual(st.verdict(json.dumps(dict(LOGIN, result=text))), st.LOGIN, text)
        self.assertIsNone(st.verdict(json.dumps([{'type': 'system'}, OK])))
        self.assertEqual(st.verdict(json.dumps([{'type': 'system'}, LOGIN])), st.LOGIN)
        self.assertEqual(st.verdict(None), st.OTHER)

    def test_a_pass_lasts_four_hours_for_one_program_srt_and_policy(self):
        now = [1_800_000_000]
        with mock.patch.object(st, 'time', mock.Mock(time=lambda: now[0])):
            self.assert_starts([True], OK)
            now[0] += 4 * 3600 - 1
            self.assert_starts([])
            now[0] += 1
            self.assert_starts([True], OK)
            now[0] -= 60  # a record from the future is no pass
            self.assert_starts([True], OK)
            self.version('2.1.401')
            self.assert_starts([True], OK)
            (self.base / 'version').write_text('0.0.84')
            self.config(version='0.0.84')
            self.assert_starts([True], OK)
            self.config('- Network: example.com\n', version='0.0.84')
            self.assert_starts([True], OK)
            self.assert_starts([])

    def test_runs_in_other_checkouts_share_one_result(self):
        self.assert_starts([True], OK)
        other = self.base / 'other-task'
        self.git('-C', str(self.main), 'worktree', 'add', '-q', str(other))
        self.git('init', '-q', '-b', 'main', str(self.base / 'second'))
        for folder in (other, self.main, self.base / 'second'):
            with self.subTest(folder=folder.name):
                os.chdir(folder)
                self.source['FNL_DISPATCH_ID'] = 'd20261203-101500-ab' + f'{len(folder.name):02x}'
                self.assert_starts([])

    def test_each_install_has_its_own_result(self):
        other = self.home / '.claude-alt'
        other.mkdir(mode=0o700)
        self.config(before='## Quota probe\n- Quota probe: on\n- Date: 2026-12-03\n- Agents: claude\n'
                           f'- Claude config: default: {self.home}/.claude\n- Claude config: alt: {other}\n\n')
        self.assert_starts([True], OK)
        self.assert_starts([True], OK, options=('--claude-config-dir', str(other)))
        self.assertEqual(sorted(path.name for path in self.state.glob('*.json')), ['alt.json', 'default.json'])

    def test_a_result_that_cannot_be_trusted_or_read_runs_the_check_again(self):
        self.assert_starts([True], OK)
        path, good = self.record(), self.record().read_bytes()
        target = self.base / 'target'
        target.write_bytes(good)

        def link():
            path.unlink()
            path.symlink_to(target)
        changes = {'not JSON': lambda: path.write_text('{'), 'not a record': lambda: path.write_text('[]'),
                   'writable by others': lambda: path.chmod(0o666), 'link': link, 'missing': path.unlink,
                   'extra field': lambda: path.write_text(json.dumps({**json.loads(good), 'more': 1})),
                   'text for a pass': lambda: path.write_text(json.dumps({**json.loads(good), 'passed': 1.5})),
                   'folder open to others': lambda: self.state.chmod(0o755)}
        for name, change in changes.items():
            with self.subTest(name):
                change()
                self.assert_starts([True], OK)
        self.assert_starts([True], OK)  # the open folder stays unused, and is never a pass
        self.assert_refuses(st.OTHER, [True], OTHER)

    def test_a_result_that_cannot_be_written_is_checked_again(self):
        write = st.dr.atomic_write

        def refuse(folder, name, data):
            if name == 'default.json':
                raise OSError('synthetic')
            return write(folder, name, data)
        with mock.patch.object(st.dr, 'atomic_write', side_effect=refuse):
            self.assert_starts([True], OK)
            self.assert_starts([True], OK)

    def test_an_unreadable_program_version_is_never_reused(self):
        self.version('unknown')
        self.assert_starts([True], OK)
        self.assert_starts([True], OK)
        self.assertEqual(list(self.state.glob('*.json')) if self.state.exists() else [], [])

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
                         {'install': 'default', 'cli': '2.1.400', 'srt': shared.VERSION, 'policy': 64, 'time': int,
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


if __name__ == '__main__':
    unittest.main()
