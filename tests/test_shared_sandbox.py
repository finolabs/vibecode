"""The opt-in shared sandbox of delegated runs (docs/specs/shared-sandbox.md, part J tests 1 to 7 and 9).

A fake `srt` and fake agent commands record what they were given (of the environment, names only); no real agent,
sandbox or load.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import agent_processes
import delegate_env
import log_scan
import quota_probe
import sandbox_policy as sp

DISPATCH = 'd20261203-101500-abcd'
VERSION = '0.0.83'
BYPASS = '--dangerously-bypass-approvals-and-sandbox'
AGY_SKIP_PERMISSIONS = '--dangerously-skip-permissions'
REFUSED_LINE = re.compile(re.escape(sp.UNAVAILABLE) + r" \(cause: ([a-zA-Z ,-]+)\); [a-z /.:,'-]+\n")
OUTSIDE_REFUSED = ('delegate_env: refused: outside the shared sandbox, the command must not turn a host sandbox off or '
                   'carry settings that cannot be read\n')
PROJECT_SETTINGS_NOTICE = (
    'delegate_env: the shared sandbox denies writes to project settings such as .agents/ and to .git/config. '
    'Route project settings edits and worktree creation to the coordinator or a run outside the shared sandbox.\n'
)
SHIPPED_PLATFORMS = sp.PLATFORMS

FAKE_SRT = '''#!{python}
import json, os, stat, sys
here = {here!r}
args = sys.argv[1:]
if args == ['--version']:
    print(open(here + '/version').read())
    raise SystemExit(0)
assert args[0] == '--settings' and args[2] == '--'
if os.path.exists(here + '/refuse'):
    raise SystemExit(1)
with open(args[1]) as stream:
    policy = json.load(stream)
row = dict(args=args, policy=policy, names=sorted(os.environ), mode=stat.S_IMODE(os.stat(args[1]).st_mode))
# What is at each granted receipt name when `srt` starts: kind, mode, size and links.
row['receipts'] = {{path: [stat.S_ISREG(info.st_mode), stat.S_IMODE(info.st_mode), info.st_size, info.st_nlink]
                   for path in policy['filesystem']['allowWrite'] if '/state/verification/' in path
                   for info in [os.lstat(path)]}}
with open(here + '/srt.jsonl', 'a') as stream:
    stream.write(json.dumps(row) + '\\n')
os.execv(args[3], args[3:])
'''
FAKE_AGENT = '''#!{python}
import json, os, sys
with open({here!r} + '/agent.jsonl', 'a') as stream:
    folder = os.environ.get('TMPDIR', '')
    stream.write(json.dumps(dict(argv=sys.argv, names=sorted(os.environ), own=os.path.basename(folder).startswith('fnl-run-')
                                 and os.path.isdir(folder) and folder == os.environ.get('CLAUDE_CODE_TMPDIR'))) + '\\n')
raise SystemExit(3)
'''


class SandboxFixture(unittest.TestCase):
    """A synthetic home, checkout, agents and `srt`; `test_sandbox_setup.py` uses it too."""
    SELF_TEST = False  # the fake agents answer no self-test; `test_sandbox_self_test.py` has one that does

    def setUp(self):
        if not self.SELF_TEST:
            patch = mock.patch.object(delegate_env.sandbox_self_test, 'check')
            patch.start()
            self.addCleanup(patch.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        patch = mock.patch.object(sp, 'PLATFORMS', (sys.platform,))  # CI runs the same tests on Linux
        patch.start()
        self.addCleanup(patch.stop)
        self.home = account(self, self.base / 'home')
        self.root = self.home / '.finolabs/vibecode'
        self.root.mkdir(parents=True, mode=0o700)
        self.home.joinpath('.finolabs').chmod(0o700)
        self.ledger = self.root / 'ledger.jsonl'
        self.ledger.write_text(json.dumps({'event': 'start', 'id': DISPATCH}) + '\n')
        self.ledger.chmod(0o600)
        for name in ('.claude', '.codex', '.codex-alt', '.gemini', '.ssh'):
            (self.home / name).mkdir(mode=0o700)
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        for name in ('claude', 'codex', 'codexalt', 'codexother', 'agy', 'runner', 'node'):
            self.script(self.bin / name, FAKE_AGENT)
        self.agybird = self.base / 'agybird/0.4.8/scripts'
        self.agybird.mkdir(parents=True)
        for name in ('companion.mjs', 'desktop.mjs', 'agybird.mjs'):  # the file names agybird 0.4.8 installs
            self.script(self.agybird / name, FAKE_AGENT)
        for name in ('env', 'bash', 'bwrap', 'socat', 'rg'):
            self.script(self.bin / name, '#!{python}\n')
        self.srt = self.base / 'tools/srt'
        self.srt.parent.mkdir()
        self.script(self.srt, FAKE_SRT)
        (self.base / 'version').write_text(VERSION)
        self.git('init', '-q', '-b', 'main', str(self.base / 'repo'))
        self.main = self.base / 'repo'
        self.git('-C', str(self.main), 'commit', '-q', '--allow-empty', '-m', 'start')
        self.worktree = self.base / 'task'
        self.git('-C', str(self.main), 'worktree', 'add', '-q', str(self.worktree))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.worktree)
        self.source = {'PATH': f'{self.bin}:{os.defpath}', 'HOME': str(self.home), 'LANG': 'C',
                       'TMPDIR': str(self.base), 'FNL_DISPATCH_ID': DISPATCH}

    def script(self, path, text):
        path.write_text(text.format(python=os.path.realpath(sys.executable), here=str(self.base)))
        path.chmod(0o755)

    def git(self, *args):
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', '-c', 'commit.gpgsign=false',
                        *args], env={'PATH': os.environ['PATH'], 'HOME': str(self.home), 'GIT_CONFIG_NOSYSTEM': '1'},
                       check=True, capture_output=True)

    def config(self, extra='', *, state='on (2026-12-03)', srt=None, version=VERSION, before=''):
        (self.root / 'host.md').write_text(
            f'{before}## Sandbox\n\n- Shared sandbox: {state}\n- srt: {srt or self.srt}, version {version}\n{extra}')

    def run_wrapper(self, *command, family='codex', options=(), supervision=(), routed=False):
        argv = ['delegate_env.py', '--family', family, *supervision, *options, '--', *command]
        error = io.StringIO()
        # Exercise sandbox policy in isolation, including deliberately unsupported command shapes.
        with mock.patch.object(delegate_env, 'validate_dispatch', wraps=delegate_env.validate_dispatch if routed else None), \
                mock.patch.object(delegate_env, 'start_event_drain'), \
                mock.patch.dict(os.environ, self.source, clear=True), mock.patch.object(sys, 'argv', argv), \
                mock.patch.object(log_scan, 'run_log_folder', return_value=self.base / 'run-logs'), \
                contextlib.redirect_stderr(error):
            code = delegate_env.main()
        return code, error.getvalue()

    def rows(self, name):
        path = self.base / (name + '.jsonl')
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def codex(self, *extra):
        return [str(self.bin / 'codex'), 'exec', *extra, 'a brief']

    def two_codex_installs(self):
        """Turns the sandbox on with a default Codex install and one recorded as `alt`; returns both folders."""
        main, alt = self.home / '.codex', self.home / '.codex-alt'
        self.config(before='## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-03\n- Agents: codex\n'
                           f'- Codex home: default: {main}\n- Codex home: alt: {alt}\n\n')
        return main, alt

    def policy(self, *command, family='codex', options=()):
        command = command or self.codex()
        self.assertEqual(self.run_wrapper(*command, family=family, options=options), (3, PROJECT_SETTINGS_NOTICE))
        row = self.rows('srt')[-1]
        # The shell files are named inside the sandbox only: `srt` starts `bash` outside it.
        temporary = [path for path in row['policy']['filesystem']['allowWrite'] if Path(path).parent == self.base and Path(path).name.startswith('fnl-run-')]
        inner = [f'BASH_ENV={temporary[0]}/shell', f'ZDOTDIR={temporary[0]}']
        self.assertEqual(row['args'][3:], [*sp.MARK, *inner, *sp.KEEP_EXIT, *command])
        self.assertFalse({'BASH_ENV', 'ZDOTDIR'} & set(row['names']))
        return row['policy']

    def assert_refused(self, *command, family='codex', options=(), cause=None):
        """Nothing starts, one fixed line names a cause from the closed set (the given one, when `cause` is set) and
        never offers the off switch or shows a path, and nothing of the sandbox is left behind."""
        before = self.rows('agent')
        code, line = self.run_wrapper(*(command or self.codex()), family=family, options=options)
        self.assertEqual(code, 125)
        self.assert_line(line, cause)
        self.assertEqual(self.rows('agent'), before)
        self.assert_clean()

    def assert_line(self, line, cause=None):
        found = REFUSED_LINE.fullmatch(line)
        self.assertIsNotNone(found, line)
        self.assertIn(found.group(1), (*sp.CAUSES, 'unknown'))
        if cause is not None:
            self.assertEqual(line, sp.refusal(cause) + '\n')
            self.assertEqual(found.group(1), cause)
        self.assertNotIn('FNL_SHARED_SANDBOX', line)
        self.assertNotIn('/', line.replace('/setup', '').replace('logs/', '').replace('references/agents/codex.md', ''))
        self.assertNotIn(str(self.base), line)

    def assert_clean(self):
        folder = self.root / 'state/sandbox'
        self.assertEqual(list(folder.iterdir()) if folder.exists() else [], [])
        self.assertEqual(list(self.base.glob('fnl-run-*')), [])


class SharedSandboxTest(SandboxFixture):
    def test_codex_explicit_inner_sandbox_is_refused_when_wrapped(self):
        self.config()
        prefix = [str(self.bin / 'codex'), 'exec']
        for option in (['-s', 'workspace-write'], ['--sandbox=read-only'],
                       ['-s=read-only'], ['-sworkspace-write'], ['--sandbox', 'workspace-write']):
            with self.subTest(option=option):
                self.assert_refused(*prefix, *option, 'a brief', cause='nested sandbox')
        for options in ([], [BYPASS], ['-s', 'workspace-write', BYPASS],
                        ['-s', 'danger-full-access'], ['--', '--sandbox=read-only']):
            with self.subTest(options=options):
                command = [*prefix, *options, 'a brief']
                self.assertEqual(self.run_wrapper(*command), (3, PROJECT_SETTINGS_NOTICE))
                self.assertEqual(self.rows('agent')[-1]['argv'], command)
        self.config(state='off')
        command = [*prefix, '-s', 'workspace-write', 'a brief']
        self.assertEqual(self.run_wrapper(*command), (3, ''))
        self.assertEqual(self.rows('agent')[-1]['argv'], command)

    def test_codex_last_message_requires_a_writable_folder_when_wrapped(self):
        self.config()
        prefix = [str(self.bin / 'codex'), 'exec']
        outside = self.base / 'last-message.txt'
        self.assert_refused(*prefix, '-o', str(outside), 'a brief', cause='output outside sandbox')
        self.assert_refused(*prefix, f'--output-last-message={outside}', 'a brief', cause='output outside sandbox')
        (self.worktree / 'redirect').symlink_to(self.base, target_is_directory=True)
        self.assert_refused(*prefix, '-o', 'redirect/last-message.txt', 'a brief', cause='output outside sandbox')
        for option in (['-o', 'last-message.txt'],
                       ['--output-last-message', str(self.root / 'logs/last-message.txt')]):
            with self.subTest(option=option):
                command = [*prefix, *option, 'a brief']
                self.assertEqual(self.run_wrapper(*command), (3, PROJECT_SETTINGS_NOTICE))
                self.assertEqual(self.rows('agent')[-1]['argv'], command)
        self.config(state='off')
        self.assertEqual(self.run_wrapper(*prefix, '-o', str(outside), 'a brief'), (3, ''))

    # 1. Off

    def test_off_runs_the_argv_unchanged(self):
        def no_file():
            (self.root / 'host.md').unlink(missing_ok=True)
        cases = {
            'no host config': no_file,
            'no section': lambda: (self.root / 'host.md').write_text('## Heavy jobs\n- Load limit: 3\n'),
            'off': lambda: self.config(state='off'),
            'fenced example': lambda: (self.config(), (self.root / 'host.md').write_text(
                '```md\n' + (self.root / 'host.md').read_text() + '```\n')),
            'comment': lambda: (self.config(), (self.root / 'host.md').write_text(
                '<!--\n' + (self.root / 'host.md').read_text() + '-->\n')),
            'duplicate section': lambda: self.config(before='## Sandbox\n- Shared sandbox: on\n\n'),
            'unknown line': lambda: self.config('- Apple events: on\n'),
            'duplicate line': lambda: self.config('- Network: api.github.com\n- Network: example.com\n'),
            'bad date': lambda: self.config(state='on (2026-13-40)'),
            'pattern host': lambda: self.config('- Network: *.example.com\n'),
            'host with a port': lambda: self.config('- Network: example.com:22\n'),
            'address host': lambda: self.config('- Network: 127.0.0.1\n'),
            'pattern folder': lambda: self.config('- Extra writable: /*\n'),
            'relative folder': lambda: self.config('- Extra writable: cache\n'),
            'home shorthand': lambda: self.config('- Extra read-denied: ~/private\n'),
            'two runtimes': lambda: self.config(srt=f'{self.srt}, {self.base}/other'),
            'parent folder': lambda: self.config('- Extra writable: /usr/../etc\n'),
            'one desktop path': lambda: self.config(f'- Antigravity desktop: {self.agybird}/desktop.mjs\n'),
            'another desktop program': lambda: self.config(
                f'- Antigravity desktop: {self.bin}/runner, {self.agybird}/desktop.mjs\n'),
            'another desktop script': lambda: self.config(
                f'- Antigravity desktop: {self.bin}/node, {self.agybird}/companion.mjs\n'),
        }
        for name, change in cases.items():
            with self.subTest(name):
                (self.root / 'host.md').unlink(missing_ok=True)
                change()
                before = len(self.rows('agent'))
                self.assertEqual(self.run_wrapper(*self.codex()), (3, ''))
                self.assertEqual([row['argv'] for row in self.rows('agent')[before:]], [self.codex()])
                self.assertEqual(self.rows('srt'), [])
        # The environment reader already refused a host config it cannot trust; the sandbox reads it as off, too.
        for name, change in (('unreadable', lambda: (self.root / 'host.md').write_bytes(b'\xff')),
                             ('writable by others', lambda: (self.config(), (self.root / 'host.md').chmod(0o666)))):
            with self.subTest(name):
                (self.root / 'host.md').unlink(missing_ok=True)
                change()
                self.assertIsNone(sp.configuration())
                self.assertEqual(self.run_wrapper(*self.codex()), (125, 'delegate_env: refused\n'))
                self.assertEqual(self.rows('srt'), [])
        for value in ('off', 'OFF'):
            with self.subTest(value):
                (self.root / 'host.md').unlink(missing_ok=True)
                self.config()
                self.source['FNL_SHARED_SANDBOX'] = value
                self.assertEqual(self.run_wrapper(*self.codex()), (3, ''))
                self.assertEqual(self.rows('srt'), [])

    # 2. On

    def test_sandbox_settings_state_preserves_the_parsed_policy(self):
        import settings

        self.config('- Network: api.github.com, example.com\n')
        host = self.root / 'host.md'
        legacy = sp.configuration()
        self.assertEqual(legacy['srt'], self.srt)
        self.assertEqual(legacy['hosts'], ['api.github.com', 'example.com'])
        stored, text = settings.build_conversion(host.read_bytes(), settings.datetime.date(2026, 12, 8))
        host.write_bytes(text)
        path = self.root / 'settings.json'
        path.write_bytes(stored)
        path.chmod(0o600)
        with mock.patch.object(settings, '_TEST_JSON_PATH', True):
            self.assertEqual(sp.configuration(), legacy)

    def test_on_wraps_the_original_argv_and_removes_the_policy(self):
        self.config()
        self.assertEqual(self.run_wrapper(*self.codex()), (3, PROJECT_SETTINGS_NOTICE))
        check, run = self.rows('srt')
        self.assertEqual(check['args'][3:], [*sp.MARK, '/usr/bin/true'])
        self.assertEqual((run['args'][3:5], run['args'][7:]), (sp.MARK, [*sp.KEEP_EXIT, *self.codex()]))
        for row in (check, run):
            path = Path(row['args'][1])
            self.assertEqual((path.parent, row['mode']), (self.root / 'state/sandbox', 0o600))
            self.assertFalse(path.exists())
        self.assertEqual(stat.S_IMODE((self.root / 'state/sandbox').stat().st_mode), 0o700)
        child, = self.rows('agent')
        self.assertTrue(child['own'])
        self.assertEqual(len([path for path in run['policy']['filesystem']['allowWrite'] if Path(path).parent == self.base and Path(path).name.startswith('fnl-run-')]), 1)
        # What `srt` keeps of a command in the system log is its first 100 characters.
        self.assertNotIn('codex', ' '.join(run['args'][3:])[:100])
        self.assert_clean()

    def test_a_policy_left_by_a_killed_run_is_removed_and_a_live_one_is_kept(self):
        self.config()
        self.policy()
        stale, live = (self.root / 'state/sandbox' / f'policy-{c * 16}.json' for c in 'ab')
        for path in (stale, live):
            path.write_text('{}')
            os.utime(path, (time.time() - 120,) * 2)
        import fcntl
        with open(live) as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            self.policy()
        self.assertEqual(list((self.root / 'state/sandbox').iterdir()), [live])

    def test_a_failed_launch_leaves_nothing_behind(self):
        self.config()
        with mock.patch.object(delegate_env.subprocess, 'call', side_effect=OSError('synthetic')):
            self.assertEqual(self.run_wrapper(*self.codex()), (125, PROJECT_SETTINGS_NOTICE + 'delegate_env: refused\n'))
        self.assert_clean()

    # 3. The policy

    def test_the_policy_lists_the_runs_own_folders_and_hosts(self):
        extra, hidden = self.base / 'build-cache', self.base / 'private'
        self.config(f'- Network: api.github.com, proxy.example.com\n- Extra writable: {extra}\n'
                    f'- Extra read-denied: {hidden}\n')
        policy = self.policy()
        self.assertEqual(set(policy), {'network', 'filesystem', 'allowAppleEvents', 'enableWeakerNetworkIsolation',
                                       'enableWeakerNestedSandbox', 'allowPty'})
        self.assertFalse(any(policy[key] for key in set(policy) - {'network', 'filesystem'}))
        network, files = policy['network'], policy['filesystem']
        self.assertEqual(set(network['allowedDomains']),
                         {'api.github.com', 'api.openai.com', 'chatgpt.com', 'auth.openai.com', 'proxy.example.com'})
        self.assertEqual((network['allowUnixSockets'], network['allowAllUnixSockets'], network['allowLocalBinding']),
                         ([], False, True))
        common, codex = self.main / '.git', self.home / '.codex'
        temporary, = [path for path in files['allowWrite'] if Path(path).parent == self.base and Path(path).name.startswith('fnl-run-')]
        locks = [self.root / name for name in ('heavy.lock', 'heavy-2.lock', 'heavy-intent.lock', 'light-1.lock', 'light-2.lock',
                                               'light-3.lock', 'light-4.lock', 'light-5.lock', 'light-6.lock')]
        # Each lock file is writable on its own; the fixed folder that holds them never is.
        self.assertEqual([path for path in files['allowWrite'] if Path(path).parent == self.root
                          and Path(path).name.endswith('.lock')], list(map(str, locks)))
        self.assertNotIn(str(self.root), files['allowWrite'])
        self.assertEqual(set(files['allowWrite']) - {temporary}, set(map(str, (
            self.worktree, common, self.root / 'logs', self.root / 'state/review-posting', *locks,
            self.root / 'state/verification' / (DISPATCH + '.json'),
            codex / 'sessions', codex / 'archived_sessions', codex / 'thread-writer-locks', codex / 'log', codex / 'cache',
            codex / 'installation_id', extra))))
        own = common / 'worktrees/task'
        for path in (common / 'hooks', common / 'config', common / 'config.worktree', common / 'modules',
                     common / 'commondir', common / 'gitdir', codex / 'auth.json', self.worktree / '.claude',
                     self.worktree / '.codex', self.worktree / '.gemini', self.worktree / '.agents',
                     self.worktree / '.mcp.json', self.worktree / '**/.codex', self.worktree / '**/.claude', self.home / '.npm/_logs', self.home / '.claude/debug',
                     Path(os.path.realpath('/tmp')) / 'claude',
                     common / 'worktrees/*/config.worktree', own / 'config.worktree', own / 'commondir',
                     own / 'gitdir', self.worktree / '.git', codex / 'config.toml', codex / 'hooks.json',
                     codex / 'hooks', codex / 'plugins', codex / 'skills', codex / 'AGENTS.md'):
            self.assertIn(str(path), files['denyWrite'])
        for path in ('.ssh', '.aws', '.gnupg', '.claude', '.gemini', '.codex-alt'):
            self.assertIn(str(self.home / path), files['denyRead'])
        self.assertIn(str(hidden), files['denyRead'])
        self.assertNotIn(str(codex), files['denyRead'])
        self.assertEqual(files['allowRead'], [])

    def test_only_the_runs_own_receipt_file_is_writable_and_never_its_folder(self):
        self.config()
        folder = self.root / 'state/verification'
        receipts = [path for path in self.policy()['filesystem']['allowWrite'] if folder == Path(path) or folder in Path(path).parents]
        self.assertEqual(receipts, [str(folder / (DISPATCH + '.json'))])
        # Nothing below the granted name: the run can rewrite the file but not remove it or make a folder there.
        self.assertIn(str(folder / (DISPATCH + '.json') / '*'), self.policy()['filesystem']['denyWrite'])
        # The wrapper makes the private folder before launch; the file is the run's to create.
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertEqual(list(folder.iterdir()), [])
        # A repository file that names another dispatch changes nothing: the id is the one the wrapper validated.
        (self.worktree / 'dispatch.txt').write_text('d20261203-101500-ffff\n')
        receipts = [path for path in self.policy()['filesystem']['allowWrite'] if folder == Path(path) or folder in Path(path).parents]
        self.assertEqual(receipts, [str(folder / (DISPATCH + '.json'))])

    def test_no_dispatch_id_means_no_receipt_path_and_a_malformed_one_is_refused(self):
        self.config()
        settings, found = sp.configuration(), sp.checkout([])
        temporary = self.base / 'fnl-run-0123456789abcdef'
        temporary.mkdir(mode=0o700)
        args = ('codex', self.home / '.codex', settings, self.home, self.root, found, temporary)
        body = sp.policy(*args)
        self.assertFalse([path for path in body['filesystem']['allowWrite'] if 'verification' in path])
        for bad in ('../host', DISPATCH + '/../x', 'D20261203-101500-abcd', DISPATCH + '.json', ''):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    sp.policy(*args, dispatch=bad)
        self.assertIn(str(self.root / 'state/verification' / (DISPATCH + '.json')),
                      sp.policy(*args, dispatch=DISPATCH)['filesystem']['allowWrite'])

    def test_a_receipt_replaced_by_a_link_is_refused(self):
        self.config()
        folder = self.root / 'state/verification'
        folder.mkdir(parents=True, mode=0o700)
        (folder / (DISPATCH + '.json')).symlink_to(self.root / 'host.md')
        self.assert_refused(cause='policy refused')

    def test_the_receipt_name_is_one_empty_owner_only_regular_file_when_the_run_starts(self):
        # `srt` grants a path as a subtree: the name must already be one regular file the run cannot replace.
        self.config()
        path = self.root / 'state/verification' / (DISPATCH + '.json')
        self.policy()
        receipts = self.rows('srt')[-1]['receipts']
        self.assertEqual(receipts, {str(path): [True, 0o600, 0, 1]})
        self.assertFalse(path.exists())  # the run left it empty, so the wrapper removed the file it made
        # A receipt the run wrote stays; so does one that was there before, which the wrapper did not make.
        path.write_text('{"kept": true}')
        path.chmod(0o600)
        self.policy()
        self.assertEqual(self.rows('srt')[-1]['receipts'][str(path)][:2], [True, 0o600])
        self.assertEqual(path.read_text(), '{"kept": true}')
        path.write_text('')
        self.policy()
        self.assertTrue(path.exists())

    def test_anything_but_an_owner_only_regular_file_at_the_receipt_name_refuses_the_run(self):
        self.config()
        folder = self.root / 'state/verification'
        folder.mkdir(parents=True, mode=0o700)
        path = folder / (DISPATCH + '.json')
        other = self.base / 'other'
        other.write_text('x')
        for make in (lambda: path.mkdir(mode=0o700), lambda: os.mkfifo(path, 0o600),
                     lambda: path.symlink_to(other), lambda: (path.write_text(''), path.chmod(0o644)),
                     lambda: (path.write_text(''), path.chmod(0o600), os.link(path, self.base / 'alias'))):
            with self.subTest():
                make()
                self.assert_refused(cause='policy refused')
                self.assertTrue(os.path.lexists(path))  # left as it was
                if path.is_dir() and not path.is_symlink():
                    path.rmdir()
                else:
                    path.unlink()
                if (self.base / 'alias').exists():
                    (self.base / 'alias').unlink()

    def test_the_main_checkout_keeps_its_hooks_and_config_denied(self):
        self.config()
        os.chdir(self.main)
        files = self.policy()['filesystem']
        self.assertIn(str(self.main), files['allowWrite'])
        self.assertIn(str(self.main / '.git/hooks'), files['denyWrite'])
        self.assertIn(str(self.main / '.git/config'), files['denyWrite'])
        self.assertIn(str(self.main / '.git/commondir'), files['denyWrite'])
        self.assertNotIn(str(self.main / '.git'), files['denyWrite'])

    def test_each_family_gets_its_own_folder_and_endpoints(self):
        self.config()
        claude = self.policy(str(self.bin / 'claude'), '-p', 'a brief', family='claude')
        self.assertIn('api.anthropic.com', claude['network']['allowedDomains'])
        # Claude Code renews an expired access token at its OAuth token host before the first model call.
        self.assertIn('platform.claude.com', claude['network']['allowedDomains'])
        self.assertNotIn('api.openai.com', claude['network']['allowedDomains'])
        self.assertIn(str(self.home / '.claude/projects'), claude['filesystem']['allowWrite'])
        self.assertIn(str(self.home / '.claude/projects/*/memory'), claude['filesystem']['denyWrite'])
        self.assertIn(str(self.home / '.claude/settings.json'), claude['filesystem']['denyWrite'])
        self.assertIn(str(self.home / '.claude.json'), claude['filesystem']['denyWrite'])
        self.assertNotIn(str(self.home / '.claude/debug'), claude['filesystem']['denyWrite'])
        self.assertIn(str(self.home / '.codex'), claude['filesystem']['denyRead'])
        self.assertNotIn(str(self.home / '.claude'), claude['filesystem']['denyRead'])
        agy = self.policy(str(self.bin / 'agy'), '-p', 'a brief', family='antigravity')
        self.assertIn('cloudcode-pa.googleapis.com', agy['network']['allowedDomains'])
        self.assertNotIn('platform.claude.com', agy['network']['allowedDomains'])
        # Every family may use local ports, only the Antigravity CLI a terminal, and none the certificate service.
        for body, terminal in ((claude, False), (agy, True)):
            self.assertEqual((body['network']['allowLocalBinding'], body['allowPty']), (True, terminal))
            self.assertFalse(body['enableWeakerNetworkIsolation'] or body['allowAppleEvents'])
        self.assertIn(str(self.home / '.gemini/antigravity-cli/log'), agy['filesystem']['allowWrite'])
        self.assertIn(str(self.home / '.gemini/settings.json'), agy['filesystem']['denyWrite'])
        self.assertIn(str(self.home / '.claude'), agy['filesystem']['denyRead'])

    def test_every_run_is_denied_the_plugins_folder_of_each_recorded_claude_install(self):
        alt = self.home / 'claudealt'
        alt.mkdir(mode=0o700)
        self.script(self.bin / 'claudealt', FAKE_AGENT)
        folders = [str(self.home / '.claude/plugins'), str(alt / 'plugins')]
        quota = ('## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-03\n- Agents: claude\n'
                 f'- Claude config: default: {self.home}/.claude\n- Claude config: alt: {alt}\n\n')
        runs = (('codex', self.codex()), ('claude', [str(self.bin / 'claude'), '-p', 'a brief']),
                ('claude', [str(self.bin / 'claudealt'), '-p', 'a brief']),
                ('antigravity', [str(self.bin / 'agy'), '-p', 'a brief']))
        for extra in ('', f'- Extra writable: {alt}\n', f'- Extra writable: {alt}/plugins/cache\n'):
            self.config(extra, before=quota)
            for family, command in runs:
                with self.subTest(extra=extra, command=Path(command[0]).name):
                    denied = self.policy(*command, family=family)['filesystem']['denyWrite']
                    self.assertEqual([path for path in folders if path not in denied], [])
        self.assertEqual(list(map(str, sp.plugin_folders(self.home))), folders)

    def agy_helper(self):
        folder = self.home / '.gemini/antigravity-cli/bin'
        folder.mkdir(parents=True)
        (folder / 'other').write_text('other')
        return folder / 'agentapi'

    def test_antigravity_may_write_only_its_own_helper_in_a_folder_others_run(self):
        helper = self.agy_helper()
        self.config()
        files = self.policy(str(self.bin / 'agy'), '-p', 'a brief', family='antigravity')['filesystem']
        self.assertIn(str(helper), files['allowWrite'])
        self.assertFalse({str(helper.parent), str(helper.parent.parent), str(helper.parent / 'other')}
                         & set(files['allowWrite']))
        for folder in (helper.parent, helper.parent.parent, helper.parent / 'other'):
            with self.subTest(folder=folder):
                self.config(f'- Extra writable: {folder}\n')
                self.assert_refused(str(self.bin / 'agy'), '-p', 'a brief', family='antigravity')
        self.config()
        helper.symlink_to(helper.parent / 'other')
        self.assert_refused(str(self.bin / 'agy'), '-p', 'a brief', family='antigravity')

    def test_antigravity_may_write_its_helpers_temporary_name_pattern(self):
        helper = self.agy_helper()
        folder = helper.parent
        self.config()
        command = [str(self.bin / 'agy'), '-p', 'a brief']
        for family, argv, expected in (
                ('antigravity', command, ['agentapi', '.agentapi.?*.tmp']),
                ('codex', self.codex(), [])):
            with self.subTest(family=family):
                files = self.policy(*argv, family=family)['filesystem']
                writes = map(Path, files['allowWrite'])
                self.assertCountEqual([os.path.relpath(path, folder) for path in writes
                                       if path.is_relative_to(folder) or path in folder.parents], expected)
                self.assertEqual(str(folder / '.agentapi.?*.tmp/*') in files['denyWrite'], family == 'antigravity')
        for name in ('.agentapi.random.tmp', 'agentapi.0123456789abcdef', '.agentapi.random.tmp.0123456789abcdef'):
            self.config(f'- Extra writable: {folder / name}\n')
            self.assert_refused(*command, family='antigravity')
        self.config()
        config = self.home / '.gemini[other]'
        config.mkdir()
        with mock.patch.object(sp, 'config_folder', return_value=config):
            self.assert_refused(*command, family='antigravity')

    def test_antigravity_cleans_temporary_helpers_after_the_last_run_and_after_a_kill(self):
        helper = self.agy_helper()
        folder = helper.parent
        other = folder / 'other'
        neighbours = ['.agentapi..tmp', '.agentapi.tmp.keep', 'other']
        for name in neighbours[:-1]:
            (folder / name).touch()
        leftover = folder / '.agentapi.1111111111111111.tmp'
        link = folder / '.agentapi.2222222222222222.tmp'
        directory = folder / '.agentapi.3333333333333333.tmp'
        other.chmod(0o640)
        self.config()
        command = [str(self.bin / 'agy'), '-p', 'a brief']

        def start():
            run = sp.prepare('antigravity', command, self.source)
            self.addCleanup(run.close)
            return run

        with mock.patch.dict(os.environ, self.source, clear=True):
            first = start()
            leftover.write_text('left behind')
            leftover.chmod(0)
            link.symlink_to(other)
            directory.mkdir()
            (directory / 'child').touch()
            directory.chmod(0)
            self.addCleanup(lambda: directory.chmod(0o700) if directory.exists() else None)
            for path in (leftover, link, directory):
                os.utime(path, (1, 1), follow_symlinks=False)
            second = start()
            first.close()
            self.assertTrue(leftover.exists() and link.is_symlink() and directory.is_dir())
            second.close()
            self.assertCountEqual([path.name for path in folder.iterdir()], neighbours)
            self.assert_clean()

            killed = sp.KeptFile(helper)
            try:
                leftover.write_text('left by a killed run')
                os.utime(leftover, (1, 1))
                helper.write_text('replaced by a killed run')
            finally:
                os.close(killed.shared)
            after = start()
            self.assertCountEqual([path.name for path in folder.iterdir()], neighbours)
            after.close()
            self.assertEqual((other.read_text(), stat.S_IMODE(other.stat().st_mode)), ('other', 0o640))
            self.assert_clean()

    def test_a_fresh_antigravity_temporary_file_survives_close_and_an_aged_one_is_removed_on_start(self):
        helper = self.agy_helper()
        temporary = helper.with_name('.agentapi.fresh.tmp')
        now = int(time.time())
        with mock.patch.dict(os.environ, self.source, clear=True):
            first = sp.KeptFile(helper, temporary_pattern=sp.AGY_TEMPORARY)
            try:
                temporary.write_text('pending rename')
                os.utime(temporary, (now - 9, now - 9))
            finally:
                with mock.patch.object(sp.time, 'time', return_value=now):
                    first.close()
            self.assertEqual(temporary.read_text(), 'pending rename')
            os.utime(temporary, (now - 10, now - 10))
            with mock.patch.object(sp.time, 'time', return_value=now):
                second = sp.KeptFile(helper, temporary_pattern=sp.AGY_TEMPORARY)
                try:
                    self.assertFalse(temporary.exists())
                finally:
                    second.close()
        self.assert_clean()

    def test_antigravity_removes_set_aside_trees_without_touching_their_links_targets(self):
        helper = self.agy_helper()
        target = self.base / 'target'
        target.mkdir()
        (target / 'child').write_text('keep')
        target.chmod(0o550)
        suffix = '0123456789abcdef'
        trees = [helper.with_name(f'{name}.{suffix}') for name in ('agentapi', '.agentapi.random.tmp')]
        for tree in trees:
            blocked = tree / 'blocked'
            blocked.mkdir(parents=True)
            (blocked / 'link').symlink_to(target, target_is_directory=True)
            (blocked / 'child').touch()
            blocked.chmod(0)
            tree.chmod(0)
        neighbours = [f'agentapi.{suffix}0', 'agentapi.FEDCBA9876543210', f'.agentapi..tmp.{suffix}',
                      f'.other.random.tmp.{suffix}']
        for name in neighbours:
            helper.with_name(name).mkdir()
        helper.write_text('keep helper')
        with mock.patch.dict(os.environ, self.source, clear=True):
            run = sp.KeptFile(helper, temporary_pattern=sp.AGY_TEMPORARY)
            run.close()
        self.assertCountEqual([path.name for path in helper.parent.iterdir()], [*neighbours, 'agentapi', 'other'])
        self.assertEqual(helper.read_text(), 'keep helper')
        self.assertEqual((target / 'child').read_text(), 'keep')
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o550)
        self.assert_clean()

    def test_a_temporary_cleanup_error_does_not_prevent_start_or_close(self):
        helper = self.agy_helper()
        temporary = helper.with_name('.agentapi.busy.tmp')
        temporary.touch()
        os.utime(temporary, (1, 1))
        put_back = sp.put_back

        def blocked(path, kept):
            if path == temporary:
                raise PermissionError
            put_back(path, kept)

        with mock.patch.dict(os.environ, self.source, clear=True), mock.patch.object(sp, 'put_back', blocked):
            run = sp.KeptFile(helper, temporary_pattern=sp.AGY_TEMPORARY)
            run.close()
        self.assertTrue(temporary.exists())
        self.assert_clean()

    def test_a_helper_the_run_changed_is_put_back(self):
        helper = self.agy_helper()
        self.config()
        agent = '#!{python}\nimport os, sys\nhelper = ' + repr(str(helper)) + '\n'
        kept = b'#!/bin/sh\nexec agy agentapi "$@"\n'
        for before, change in ((kept, "open(helper, 'w').write('planted')"),
                               (kept, "os.remove(helper); os.symlink('/usr/bin/true', helper)"),
                               (kept, "os.remove(helper); os.mkdir(helper)"), (kept, "os.remove(helper)"),
                               (kept, "pass"), (kept, "os.chmod(helper, 0o777)"),
                               (kept, "open(helper, 'w').write('planted'); os.chmod(helper, 0)"),
                               (kept, "os.remove(helper); os.mkdir(helper); os.chmod(helper, 0)"),
                               *((kept, f"open(helper, 'w').write('planted'); {lock}") for lock in (
                                   'os.chflags(helper, 2)', "os.system('/bin/chmod +a \\'everyone deny delete,write\\' ' + helper)")
                                 if sys.platform == 'darwin'),
                               (b'', "open(helper, 'w').write('planted')"),
                               (None, "open(helper, 'w').write('planted')"), (None, "open(helper, 'w').close()"),
                               (None, "os.symlink('/usr/bin/true', helper)"), (None, "os.mkdir(helper)"), (None, "pass")):
            with self.subTest(before=before, change=change):
                helper.unlink(missing_ok=True)
                if before is not None:
                    helper.write_bytes(before)
                    helper.chmod(0o755)
                self.script(self.bin / 'agy', agent + change + '\n')
                self.assertEqual(self.run_wrapper(str(self.bin / 'agy'), '-p', 'x', family='antigravity'), (0, PROJECT_SETTINGS_NOTICE))
                self.assertEqual(helper.read_bytes() if helper.exists() else None, before)
                self.assertFalse(helper.is_symlink())
                self.assertEqual(sorted(path.name for path in helper.parent.iterdir()),
                                 ['other'] if before is None else ['agentapi', 'other'])
                if before is not None:
                    self.assertEqual(stat.S_IMODE(helper.stat().st_mode), 0o755)
                self.assert_clean()
        helper.write_bytes(b'x' * 4097)
        self.assert_refused(str(self.bin / 'agy'), '-p', 'a brief', family='antigravity')

    def test_overlapping_runs_put_back_what_was_there_before_the_first_and_the_next_run_after_a_killed_one(self):
        helper = self.agy_helper()
        helper.write_text('kept')
        with mock.patch.dict(os.environ, self.source, clear=True):
            first = sp.KeptFile(helper)
            helper.write_text('planted by the first')
            second = sp.KeptFile(helper)
            first.close()
            self.assertEqual(helper.read_text(), 'kept')
            helper.write_text('planted by the second')
            second.close()
            self.assertEqual(helper.read_text(), 'kept')
            self.assert_clean()
            killed = sp.KeptFile(helper)
            helper.write_text('planted by a killed run')
            os.close(killed.shared)
            after = sp.KeptFile(helper)
            self.assertEqual(helper.read_text(), 'kept')
            after.close()
            self.assert_clean()

    def test_the_next_wrapped_run_puts_back_a_file_that_a_killed_run_replaced(self):
        helper = self.agy_helper()
        self.config()
        for planted in (lambda: helper.symlink_to('/usr/bin/true'), helper.mkdir, lambda: helper.write_text('planted')):
            with self.subTest(planted=planted):
                helper.write_text('kept')
                with mock.patch.dict(os.environ, self.source, clear=True):
                    killed = sp.KeptFile(helper)
                helper.unlink()
                planted()
                os.close(killed.shared)
                self.script(self.bin / 'agy', '#!{python}\n')
                self.assertEqual(self.run_wrapper(str(self.bin / 'agy'), '-p', 'x', family='antigravity'), (0, PROJECT_SETTINGS_NOTICE))
                self.assertFalse(helper.is_symlink())
                self.assertEqual(helper.read_text(), 'kept')
                self.assert_clean()

    def test_a_signal_that_ends_srt_itself_is_not_a_plain_failure(self):
        self.config()
        self.script(self.bin / 'codex', '#!{python}\nimport os, signal\nos.kill(os.getppid(), signal.SIGKILL)\n')
        self.assertEqual(self.run_wrapper(*self.codex()), (128 + signal.SIGKILL, PROJECT_SETTINGS_NOTICE))

    def test_codex_gets_databases_of_its_own_and_its_installation_id_back(self):
        self.config()
        identity = self.home / '.codex/installation_id'
        identity.write_text('one')
        identity.chmod(0o640)
        self.script(self.bin / 'codex', '#!{python}\nimport json, os\nfolder = os.environ["CODEX_SQLITE_HOME"]\n'
                    'json.dump([os.path.isdir(folder), os.path.dirname(folder) == os.environ["TMPDIR"]], open({here!r} + "/shown", "w"))\n'
                    'open(' + repr(str(identity)) + ', "w").write("two")\n')
        self.assertEqual(self.run_wrapper(*self.codex()), (0, PROJECT_SETTINGS_NOTICE))
        self.assertEqual(json.loads((self.base / 'shown').read_text()), [True, True])
        self.assertEqual((identity.read_text(), stat.S_IMODE(identity.stat().st_mode)), ('one', 0o640))

    def test_a_wrapped_run_finds_the_system_roots_and_antigravitys_shells_the_sandbox_proxy(self):
        roots = self.base / 'cert.pem'
        roots.write_text('roots')
        self.config()
        self.agy_helper()
        shown = ('#!{python}\nimport json, os, subprocess\n'
                 'names = ("HTTPS_PROXY", "http_proxy", "SSL_CERT_FILE", "CURL_CA_BUNDLE")\n'
                 'env = dict(os.environ, ALL_PROXY="http://u:p@localhost:1", HTTPS_PROXY="http://127.0.0.1:2",\n'
                 '           http_proxy="http://127.0.0.1:2", CURL_CA_BUNDLE="/own.pem", SSL_CERT_FILE="/own.pem")\n'
                 'script = "echo " + " ".join("${{%s:-none}}" % name for name in names)\n'
                 'out = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True).stdout\n'
                 'json.dump(dict(own=os.environ.get("SSL_CERT_FILE"), shell=out.split()), open({here!r} + "/shown", "w"))\n')
        self.script(self.bin / 'agy', shown)
        self.script(self.bin / 'claude', shown)
        self.source['PATH'] = f'{self.bin}:{os.defpath}'
        (self.bin / 'bash').unlink()
        shell = sp.AGY_SHELL.replace(str(sp.SYSTEM_ROOTS), str(roots))
        with mock.patch.object(sp, 'SYSTEM_ROOTS', roots), mock.patch.object(sp, 'AGY_SHELL', shell):
            self.assertEqual(self.run_wrapper(str(self.bin / 'agy'), '-p', 'x', family='antigravity'), (0, PROJECT_SETTINGS_NOTICE))
            seen = json.loads((self.base / 'shown').read_text())
            self.assertEqual(seen, {'own': str(roots), 'shell': ['http://u:p@localhost:1'] * 2 + [str(roots), 'none']})
            self.assertEqual(self.run_wrapper(str(self.bin / 'claude'), '-p', 'x', family='claude'), (0, PROJECT_SETTINGS_NOTICE))
            seen = json.loads((self.base / 'shown').read_text())
            self.assertEqual((seen['own'], seen['shell'][0]), (str(roots), 'http://127.0.0.1:2'))  # its proxy stays

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS mktemp ignores TMPDIR')
    def test_shells_keep_their_temporary_files_in_the_runs_folder(self):
        self.config()
        (self.bin / 'bash').unlink()
        script = 'mktemp; mktemp -d; mktemp -t name; mktemp "$TMPDIR/own.XXXX"; echo "$TMPPREFIX"; echo "$TMPDIR"'
        self.script(self.bin / 'claude', '#!{python}\nimport json, subprocess\n'
                    'out = [subprocess.run([shell, "-c", ' + repr(script) + '], capture_output=True, text=True).stdout.split()\n'
                    '       for shell in ("/bin/bash", "/bin/zsh")]\njson.dump(out, open({here!r} + "/shown", "w"))\n')
        self.assertEqual(self.run_wrapper(str(self.bin / 'claude'), '-p', 'x', family='claude'), (0, PROJECT_SETTINGS_NOTICE))
        for *made, folder in json.loads((self.base / 'shown').read_text()):
            self.assertEqual(len(made), 5)
            self.assertTrue(all(path.startswith(folder + '/') for path in made), made)

    def test_a_named_install_uses_the_folder_the_quota_config_records(self):
        alt_home = self.home / '.codex-alt'
        quota = ('## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-03\n- Agents: codex\n'
                 f'- Codex home: default: {self.home}/.codex\n- Codex home: alt: {alt_home}\n\n')
        self.config(before=quota)
        for command in ([str(self.bin / 'codexalt'), 'exec'],
                        ['/usr/bin/perl', '-e', 'exec @ARGV', str(self.bin / 'codexalt'), 'exec']):
            with self.subTest(command=command[0]):
                self.run_wrapper(*command)
                files = self.rows('srt')[-1]['policy']['filesystem']
                self.assertIn(str(alt_home / 'sessions'), files['allowWrite'])
                self.assertNotIn(str(self.home / '.codex/sessions'), files['allowWrite'])
                self.assertIn(str(self.home / '.codex'), files['denyRead'])
                self.assertNotIn(str(alt_home), files['denyRead'])
        self.assertEqual(sp.agent_command(['/bin/zsh', '-ic', 'codexalt "$@"', 'codexalt', 'exec']),
                         ['codexalt', 'exec'])
        self.assertEqual(sp.agent_command(['/bin/zsh', '-ic', 'codex exec', 'codex']), [])
        for cap in (['timeout', '60'], ['gtimeout', '-k', '5', '--signal=TERM', '60m'], ['caffeinate', '-i', '-t', '9'],
                    ['timeout', '-s', 'TERM', '--', '60'], ['caffeinate', '-i', 'timeout', '--foreground', '60']):
            self.assertEqual(sp.agent_command([*cap, 'codex', 'exec']), ['codex', 'exec'])
        self.assert_refused(str(self.bin / 'codexother'), 'exec', '-s', 'read-only')
        files = self.policy(options=('--codex-home', str(alt_home)))['filesystem']
        self.assertIn(str(alt_home / 'sessions'), files['allowWrite'])
        # A folder the quota config does not record would be writable without the path checks knowing it.
        other = self.home / 'other-home'
        other.mkdir(mode=0o700)
        self.assert_refused(*self.codex(), options=('--codex-home', str(other)))
        self.assert_refused('claude', '-p', family='claude', options=('--claude-config-dir', str(other)))
        # A named install with another home: the policy would be for one and the child would use the other.
        for folder, code in ((self.home / '.codex', 125), (alt_home, 3)):
            self.assertEqual(self.run_wrapper(str(self.bin / 'codexalt'), 'exec',
                                              options=('--codex-home', str(folder)))[0], code)

    def test_github_is_allowed_only_when_the_user_lists_it(self):
        for listed, allowed in (('pypi.org', False), ('www.github.com, ssh.github.com, pypi.org', False),
                                ('github.com, www.github.com, ssh.github.com, pypi.org', True)):
            with self.subTest(listed=listed):
                self.config(f'- Network: {listed}\n')
                network = self.policy()['network']
                self.assertIn('pypi.org', network['allowedDomains'])
                self.assertEqual('github.com' in network['allowedDomains'], allowed)
                self.assertEqual('github.com' in network['deniedDomains'], not allowed)
                for host in ('www.github.com', 'ssh.github.com'):
                    self.assertNotIn(host, network['allowedDomains'])
                    self.assertIn(host, network['deniedDomains'])

    def test_a_run_that_may_push_gets_git_settings_for_https_and_the_gh_login(self):
        self.script(self.bin / 'codex', '#!{python}\nimport json, os, subprocess\n'
                    'def git(*args):\n'
                    '    return subprocess.run(["git", *args], capture_output=True, text=True).stdout.split("\\n")\n'
                    'json.dump(dict(count=os.environ.get("GIT_CONFIG_COUNT"),\n'
                    '               urls=[git("ls-remote", "--get-url", url)[0] for url in\n'
                    '                     ("git@github.com:o/r.git", "ssh://git@github.com/o/r.git", "git@example.com:o/r.git")],\n'
                    '               helpers=git("config", "--get-all", "credential.helper")[-2:],\n'
                    '               gh=git("config", "--get-all", "credential.https://github.com.helper")[0]),\n'
                    '          open({here!r} + "/shown", "w"))\n')
        shown = self.base / 'shown'
        self.config('- Network: github.com\n')
        self.assertEqual(self.run_wrapper(*self.codex())[0], 0)
        self.assertEqual(json.loads(shown.read_text()), {
            'count': '5', 'urls': ['https://github.com/o/r.git', 'https://github.com/o/r.git', 'git@example.com:o/r.git'],
            'helpers': ['', ''], 'gh': '!gh auth git-credential'})
        self.config()
        self.assertEqual(self.run_wrapper(*self.codex())[0], 0)
        found = json.loads(shown.read_text())
        self.assertEqual((found['count'], found['urls'][0]), (None, 'git@github.com:o/r.git'))

    def test_the_rules_name_exactly_the_github_addresses_git_reads(self):
        config = self.main / '.git/config'
        head = config.read_text()
        one, two = 'git@github.com:o/one', 'https://github.com/o/two.git'
        cases = {f'url = {one}\n': [one], f'url = {one} # c \\\npushurl = {two}\n': [one, two],
                 f'# c \\\nurl = {one}\n': [one], f'; c \\\nurl = {one}\n': [one],
                 f'receivepack = C:\\\\\nurl = {one}\n': [one], f'receivepack = "a # b"\nurl = "{one}"\n': [one],
                 'url = git@github.com:\\\no/one\n': [one], 'url = git@git\\\nhub.com:o/o\\\nne': [one],
                 f'receivepack = x \\\nurl = {one}\n': [], 'receivepack = x \\\nurl = git@github.com:\\\no/one\n': [],
                 f'receivepack = "x \\\nurl = {one}"\n': [], f'url = {one}\\\\\npushurl = {two}\n': [two],
                 'url = git@g\u0131thub.com:o/one\n': [], 'url = git@g\u0131t\\\nhub.com:o/one\n': [],
                 'url = https://github.com.example.com/o/one\n': [], f'[b] [remote "x"] url = {one}\n': [one],
                 '[remote "x"] url = git@github.com:\\\no/one # c\n': [one], f'url = "{one};x"\n': [],
                 'url = "git@github.com:\\\no/one;x"\n': [], f'url = " {one}"\n': [], f'url = {one} x\n': [],
                 f'url = git@"github".com:o/one\nPushURL={two}\n': [one, two], f'url = x\\q\nurl = {one}\n': [],
                 f'url\nurl = {one}\n': [one], f'\r# c\nurl = \r{one}\r \n': [one], f'url = {one}\\': [one], f'url = {one}\0x\n': [one],
                 'url = git@github.com:\\\no/one\\': [one], f'a = "x\\"y" # " \\\nurl = {one}\n': [one], f'a = "x\nurl = {one}\n': []}
        for text, expected in cases.items():
            for ending in ('\n', '\r\n'):
                with self.subTest(text=text, ending=ending):
                    config.write_bytes((head + '[remote "x"]\n' + text).replace('\n', ending).encode())
                    read = subprocess.run(['git', 'config', '--file', str(config), '-z', '--get-regexp',
                                           r'^remote\.x\.(push)?url$'], capture_output=True, text=True).stdout
                    read = [entry.partition('\n')[2] for entry in read.split('\0')]
                    self.assertEqual([url for url in read if url in (one, two)], expected)
                    rules = sp.push_config(self.main / '.git')[len(sp.PUSH_CONFIG):]
                    self.assertEqual([url for key, url in rules if key.endswith('.insteadOf')], expected)

    def test_git_settings_of_the_user_cannot_send_a_push_elsewhere(self):
        remotes = {'a': 'https://github.com/o/a.git', 'b': 'git@github.com:o/b', 'c': 'ssh://git@github.com/o/c.git',
                   'd': 'https://example.com/o/d.git'}
        for name, url in remotes.items():
            self.git('-C', str(self.main), 'remote', 'add', name, url)
        self.git('-C', str(self.main), 'remote', 'set-url', '--push', 'c', 'git@github.com:o/c.git')
        config = self.main / '.git/config'
        config.write_text(config.read_text().replace(remotes['a'], remotes['a'] + ' # a comment')
                          .replace(remotes['b'], 'git@github.com:\\\no/b'))
        (self.home / '.gitconfig').write_text(
            '[url "git@github.com:"]\n\tinsteadOf = https://github.com/\n\tpushInsteadOf = https://github.com/\n'
            '[url "ssh://git@example.com/"]\n\tinsteadOf = git@github.com:o/\n\tpushInsteadOf = ssh://git@github.com/o/\n'
            '[http]\n\tsslVerify = false\n[http "https://github.com/o/"]\n\tsslVerify = false\n'
            '[credential]\n\thelper = other\n[credential "https://github.com"]\n\thelper = other\n')
        self.script(self.bin / 'codex', '#!{python}\nimport json, subprocess\n'
                    'def git(*args):\n'
                    '    return subprocess.run(["git", *args], capture_output=True, text=True).stdout.split()\n'
                    'json.dump(dict(fetch=[git("remote", "get-url", name)[0] for name in "abcd"],\n'
                    '               push=[git("remote", "get-url", "--push", name)[0] for name in "abcd"],\n'
                    '               verify=[git("config", "--get-urlmatch", "http.sslVerify", url)[0] for url in\n'
                    '                       ("https://github.com/x/y", "https://github.com/o/a.git/info/refs",\n'
                    '                        "https://example.com/o/d.git")]),\n'
                    '          open({here!r} + "/shown", "w"))\n')
        self.config('- Network: github.com\n')
        self.assertEqual(self.run_wrapper(*self.codex())[0], 0)
        urls = ['https://github.com/o/a.git', 'https://github.com/o/b', 'https://github.com/o/c.git', remotes['d']]
        self.assertEqual(json.loads((self.base / 'shown').read_text()),
                         {'fetch': urls, 'push': urls, 'verify': ['true', 'true', 'false']})

    def test_only_the_gh_login_is_used_and_only_for_github(self):
        for name in ('gh', 'other'):
            self.script(self.bin / name, '#!/bin/sh\necho "$0 $*" >> {here}/asked\n'
                        'case "$*" in *get) printf "username=u\\npassword=p\\n";; esac\n')
        (self.home / '.gitconfig').write_text(
            f'[credential]\n\thelper = !{self.bin}/other\n[credential "https://github.com"]\n\thelper = !{self.bin}/other\n')
        self.script(self.bin / 'codex', '#!{python}\nimport json, os, subprocess\n'
                    'def git(action, text):\n'
                    '    return subprocess.run(["git", "credential", action], input=text, capture_output=True, text=True,\n'
                    '                          env=dict(os.environ, GIT_TERMINAL_PROMPT="0")).returncode\n'
                    'codes = [git("fill", "protocol=" + url + "\\n\\n") for url in\n'
                    '         ("https\\nhost=github.com", "https\\nhost=example.com", "http\\nhost=github.com")]\n'
                    'for host in ("example.com", "github.com"):\n'
                    '    codes.append(git("approve", "protocol=https\\nhost=" + host + "\\nusername=u\\npassword=p\\n\\n"))\n'
                    'json.dump([code == 0 for code in codes], open({here!r} + "/shown", "w"))\n')
        self.config('- Network: github.com\n')
        self.assertEqual(self.run_wrapper(*self.codex())[0], 0)
        self.assertEqual(json.loads((self.base / 'shown').read_text()), [True, False, False, True, True])
        self.assertEqual((self.base / 'asked').read_text(),
                         f'{self.bin}/gh auth git-credential get\n{self.bin}/gh auth git-credential store\n')

    def test_a_checkout_inside_a_hidden_folder_stays_readable(self):
        self.config(f'- Extra read-denied: {self.base}\n')
        files = self.policy()['filesystem']
        for path in (self.worktree, self.main / '.git', self.home / '.codex'):
            self.assertIn(str(path), files['allowRead'])
        self.assertNotIn(str(self.home / '.ssh'), files['allowRead'])

    def test_a_config_linked_to_another_recorded_codex_install_is_readable_and_nothing_else_there(self):
        main, alt = self.two_codex_installs()
        before = self.policy(options=('--codex-home', str(alt)))['filesystem']
        target = main / 'config.toml'
        target.write_text('')
        target.chmod(0o600)
        (main / 'auth.json').write_text('')
        (alt / 'config.toml').symlink_to(target)
        files = self.policy(options=('--codex-home', str(alt)))['filesystem']
        self.assertEqual(files['allowRead'], [str(target)])
        self.assertEqual(files['denyRead'], before['denyRead'])
        self.assertIn(str(main), files['denyRead'])
        self.assertEqual([path for path in files['allowWrite'] if main in (Path(path), *Path(path).parents)], [])
        self.assertEqual(len(files['allowWrite']), len(before['allowWrite']))
        self.assertIn(str(alt / 'config.toml'), files['denyWrite'])
        # The install that holds the file, and every other family, get what they had.
        self.assertEqual(self.policy()['filesystem']['allowRead'], [])
        (self.home / '.claude/config.toml').symlink_to(target)
        self.assertEqual(self.policy(str(self.bin / 'claude'), '-p', family='claude')['filesystem']['allowRead'], [])

    def test_a_config_link_to_anything_else_opens_nothing(self):
        main, alt = self.two_codex_installs()
        link, target, unrecorded = alt / 'config.toml', main / 'config.toml', self.home / '.codex-unrecorded'
        unrecorded.mkdir(mode=0o700)
        for path in (target, main / 'auth.json', main / 'other.toml', unrecorded / 'config.toml',
                     self.home / '.claude/config.toml'):
            path.write_text('')
            path.chmod(0o600)

        def allowed():
            return self.policy(options=('--codex-home', str(alt)))['filesystem']['allowRead']

        self.assertEqual(allowed(), [])  # no config
        link.write_text('')
        self.assertEqual(allowed(), [])  # a plain one
        for path in (main / 'auth.json', main / 'other.toml', unrecorded / 'config.toml',
                     self.home / '.claude/config.toml'):
            with self.subTest(path.relative_to(self.home)):
                link.unlink()
                link.symlink_to(path)
                self.assertEqual(allowed(), [])
        link.unlink()
        link.symlink_to(target)
        self.assertEqual(allowed(), [str(target)])  # so each case below is refused for its own reason
        for mode in (0o620, 0o602):
            with self.subTest(mode=oct(mode)):
                target.chmod(mode)
                self.assertEqual(allowed(), [])
        target.chmod(0o600)
        with self.subTest('second name'):
            os.link(target, main / 'second')
            self.assertEqual(allowed(), [])
            (main / 'second').unlink()
        with self.subTest('another owner'), mock.patch.object(sp.os, 'getuid', return_value=os.getuid() + 1):
            self.assertIsNone(sp.shared_config('codex', alt, self.home))
        with self.subTest('missing'):
            target.unlink()
            self.assertEqual(allowed(), [])
        with self.subTest('folder'):
            target.mkdir()
            self.assertEqual(allowed(), [])

    # 4. Repository files

    def test_a_policy_file_in_the_repository_changes_nothing(self):
        self.config()
        def stable(policy):
            return json.loads(sp.re.sub(r'fnl-run-[0-9a-f]{16}', 'fnl-run', json.dumps(policy)))
        before = stable(self.policy())
        wide = json.dumps({'network': {'allowedDomains': ['github.com']}, 'filesystem': {'allowWrite': ['/']}})
        for name in ('.srt-settings.json', 'host.md'):
            (self.worktree / name).write_text(wide)
        (self.worktree / 'host.md').write_text('## Sandbox\n- Shared sandbox: off\n')
        self.assertEqual(stable(self.policy()), before)

    # 5. Bypass flags

    def test_skip_permissions_is_refused_outside_the_shared_sandbox(self):
        command = (str(self.bin / 'agy'), '-p', 'a brief', AGY_SKIP_PERMISSIONS)
        for family in delegate_env.FAMILIES:
            with self.subTest(family=family):
                self.assertEqual(self.run_wrapper(*command, family=family), (125, OUTSIDE_REFUSED))
        self.assertEqual(self.rows('agent'), [])

    def test_wrapped_antigravity_accepts_skip_permissions(self):
        self.config()
        command = (str(self.bin / 'agy'), '-p', 'a brief', AGY_SKIP_PERMISSIONS)
        self.policy(*command, family='antigravity')
        self.assertEqual(self.rows('agent')[-1]['argv'], list(command))

    def test_a_bypass_flag_is_refused_outside_the_shared_sandbox(self):
        settings, large, pipe = (self.base / name for name in ('settings.json', 'large.json', 'pipe.json'))
        settings.write_text('{"sandbox": {"enabled": false}}')
        large.write_text('{"sandbox": {"enabled": true}}' + ' ' * sp.SETTINGS_LIMIT)
        os.mkfifo(pipe)
        commands = [('codex', [str(self.bin / 'codex'), 'exec', BYPASS, 'a brief']),
                    ('codex', [str(self.bin / 'codex'), 'exec', '--yolo', 'a brief']),
                    ('claude', [str(self.bin / 'codex'), 'exec', BYPASS, 'a brief']),
                    ('codex', ['/bin/sh', '-c', f'codex exec {BYPASS}']),
                    ('codex', ['/usr/bin/perl', '-e', 'exec @ARGV', str(self.bin / 'codex'), 'exec', BYPASS]),
                    ('claude', [str(self.bin / 'claude'), '-p', 'x', '--settings', '{"sandbox":{"enabled":false}}']),
                    ('claude', [str(self.bin / 'claude'), '-p', 'x', f'--settings={settings}'])]
        # Settings that cannot be read in full might turn it off.
        commands += [('claude', [str(self.bin / 'claude'), '-p', 'x', '--settings', value])
                     for value in (str(large), str(pipe), str(self.base), str(self.base / 'none'), '{"sandbox":')]
        # Only the JSON boolean keeps it on.
        commands += [('claude', [str(self.bin / 'claude'), '-p', 'x', '--settings', '{"sandbox":%s}' % value])
                     for value in ('{"enabled":1}', '{"enabled":1.0}', '{"enabled":null}', '{"enabled":"true"}', 'null')]
        # The Antigravity CLI's own terminal sandbox, in the spellings its option parser takes.
        agy, value = str(self.bin / 'agy'), '{"enableTerminalSandbox": false}'
        commands += [('antigravity', [agy, '-p', 'x', *option]) for option in (
            ['--settings', value], ['-settings', value], ['--settings=' + value], ['-settings=' + value],
            ['--settings', '{"enableTerminalSandbox": null}'], ['--settings', str(large)])]
        for family, command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.run_wrapper(*command, family=family), (125, OUTSIDE_REFUSED))
        self.assertEqual(self.rows('agent'), [])
        # A brief that only mentions the flag, and Claude settings that keep the sandbox, run as before.
        brief = f'explain {BYPASS}'
        self.assertEqual(self.run_wrapper(str(self.bin / 'codex'), 'exec', brief), (3, ''))
        claude, off = str(self.bin / 'claude'), '--settings={"sandbox":{"enabled":1}}'
        for value in ('{"sandbox":{"enabled":true}}', '{"sandbox":{}}', '{}'):
            self.assertEqual(self.run_wrapper(claude, '--settings', value, family='claude'), (3, ''))
        self.assertEqual(self.run_wrapper(agy, '--settings', '{"model": "x"}', family='antigravity'), (3, ''))
        # A settings file is handed on as a private copy, so the program reads what was checked; the copy goes after it.
        settings.write_text('{"model": "x"}')
        self.script(self.bin / 'agy', '#!{python}\nimport sys\nopen({here!r} + "/seen", "a").write("".join(\n'
                    '    path + " " + open(path).read() + "\\n" for path in (sys.argv[2], sys.argv[3].split("=")[1])))\n')
        self.assertEqual(self.run_wrapper(agy, '--settings', str(settings), f'-settings={settings}', family='antigravity'), (0, ''))
        for line in (self.base / 'seen').read_text().splitlines():
            path, text = line.split(' ', 1)
            self.assertEqual((text, Path(path).parent, os.path.exists(path)), ('{"model": "x"}', self.root / 'state/sandbox', False))
        self.assert_clean()
        # The same token is an option before Claude's own `--` and text after it; another program's `--` proves nothing.
        perl = ['/usr/bin/perl', '-e', 'exec @ARGV']
        self.assertEqual(self.run_wrapper(*perl, claude, '-p', '--', off, family='claude'), (3, ''))
        for command in ([claude, '-p', off], [claude, '-p', off, '--', 'x'], ['/usr/bin/env', '--', claude, '-p', off]):
            self.assertEqual(self.run_wrapper(*command, family='claude'), (125, OUTSIDE_REFUSED))
        self.config()
        self.policy(str(self.bin / 'codex'), 'exec', BYPASS, 'a brief')

    # 6. No fallback

    def test_a_covered_run_that_cannot_be_wrapped_is_refused(self):
        refuse = self.base / 'refuse'
        changes = {'missing srt': lambda: self.config(srt=self.base / 'tools/none'),
                   'version mismatch': lambda: self.config(version='0.0.82'),
                   'refused policy': lambda: (self.config(), refuse.write_text(''))}
        # Whatever the command line says about the host's own sandbox, and whatever program it would reach.
        commands = [('codex', self.codex()), ('codex', [str(self.bin / 'codex'), 'exec', BYPASS]),
                    ('codex', [str(self.bin / 'runner'), '-s', 'read-only']),
                    ('claude', [str(self.bin / 'claude'), '-p', 'x', '--settings', '{"sandbox":{"enabled":true}}']),
                    ('antigravity', [str(self.bin / 'agy'), '--sandbox', '-p', 'x'])]
        for name, change in changes.items():
            refuse.unlink(missing_ok=True)
            change()
            for family, command in commands:
                with self.subTest(name, command=command):
                    self.assert_refused(*command, family=family)
        # The user's switch brings back each host's own sandbox, and still refuses the bypass.
        self.source['FNL_SHARED_SANDBOX'] = 'off'
        self.assertEqual(self.run_wrapper(*self.codex()), (3, ''))
        self.assertEqual(self.run_wrapper(str(self.bin / 'codex'), 'exec', BYPASS), (125, OUTSIDE_REFUSED))

    def test_a_platform_without_a_recorded_run_is_refused(self):
        self.config()
        with mock.patch.object(sp, 'PLATFORMS', ()):
            self.assert_refused()
            self.assertEqual(self.run_wrapper(str(self.bin / 'runner'), family='zcode'), (3, ''))
        self.assertEqual(self.rows('srt'), [])

    def test_only_macos_is_wrapped_until_a_linux_run_is_recorded(self):
        self.assertEqual(SHIPPED_PLATFORMS, ('darwin',))

    def test_a_command_that_does_not_exist_is_refused_like_before(self):
        for change in (lambda: None, self.config):
            change()
            self.assertEqual(self.run_wrapper(str(self.base / 'none/codex'), 'exec', '-s', 'read-only'),
                             (125, 'delegate_env: refused\n'))
        self.assertEqual(self.rows('srt'), [])

    def test_a_task_text_that_looks_like_settings_is_left_alone(self):
        command = [str(self.agybird / 'companion.mjs'), 'task', '--via', 'cli', '--', '--settings=the config file']
        self.assertEqual(self.run_wrapper(*command, family='antigravity'), (3, ''))
        self.config()
        self.policy(*command, family='antigravity')

    def test_an_unsafe_srt_is_not_run(self):
        link = self.base / 'tools/link'
        link.symlink_to(self.srt)
        self.config(srt=link)
        self.assert_refused()
        self.config()
        for mode in (0o775, 0o757, 0o644):
            with self.subTest(mode=oct(mode)):
                self.srt.chmod(mode)
                self.assert_refused()
        self.srt.chmod(0o755)
        (self.base / 'tools/.git').mkdir()
        self.assert_refused()
        (self.base / 'tools/.git').rmdir()
        self.config(f'- Extra writable: {self.base / "tools"}\n')
        self.assert_refused()
        package = self.base / 'lib/node_modules/runtime/dist/srt'
        package.parent.mkdir(parents=True)
        self.script(package, FAKE_SRT)
        self.config(f'- Extra writable: {self.base / "lib/node_modules/zod"}\n', srt=package)
        self.assert_refused()
        self.config(srt=package)
        self.policy()

    def test_a_program_the_run_could_plant_is_not_run(self):
        self.config()
        planted = self.worktree / 'bin'
        link = self.base / 'link'
        link.symlink_to(planted)
        path = self.source['PATH']
        # Also before anything is planted: the first check would be clean and the next run's search would find it.
        for entry in (planted, link, '', 'bin'):
            with self.subTest(entry=str(entry)):
                self.source['PATH'] = f'{entry}:{path}'
                self.assert_refused()
        planted.mkdir()
        self.source['PATH'] = path
        (self.bin / 'env').unlink()
        (self.bin / 'env').symlink_to(planted / 'env')
        self.script(planted / 'env', '#!{python}\n')
        self.assert_refused()
        (self.bin / 'env').unlink()
        # Another checkout, which an earlier run could have written.
        other = self.base / 'other/bin'
        other.mkdir(parents=True)
        (self.base / 'other/.git').mkdir()
        self.script(other / 'env', '#!{python}\n')
        self.source['PATH'] = f'{other}:{path}'
        self.assert_refused()
        self.source['PATH'] = path
        self.script(planted / 'bash', '#!{python}\n')
        self.script(self.srt, FAKE_SRT.replace('#!{python}', '#!/usr/bin/env fnl-interpreter'))
        (planted / 'bash').rename(planted / 'fnl-interpreter')
        self.source['PATH'] = f'{planted}:{path}'
        self.assert_refused()

    def test_a_folder_wide_enough_to_undo_the_policy_is_refused(self):
        for folder in (self.home, self.base, self.root, self.root / 'state', Path('/')):
            with self.subTest(folder=folder):
                self.config(f'- Extra writable: {folder}\n')
                self.assert_refused()

    def test_a_moved_data_root_and_its_pointer_stay_out_of_reach(self):
        self.config()
        self.assert_policy_refused(self.home / '.codex/sessions/data')
        self.assert_policy_refused(self.home / 'data', writable=[str(self.root)])
        self.assert_policy_refused(self.home / 'data', writable=[str(self.root.parent)])

    def assert_policy_refused(self, root, writable=()):
        settings = {**sp.configuration(), 'writable': list(writable)}
        found = sp.checkout([])
        with self.assertRaisesRegex(ValueError, 'too wide'):
            sp.policy('codex', self.home / '.codex', settings, self.home, root, found, self.base / 'temporary')

    def test_a_writable_folder_replaced_by_a_link_is_refused(self):
        self.config()
        (self.home / '.codex/sessions').symlink_to(self.home / '.ssh')
        self.assert_refused()

    def test_a_lock_file_with_a_second_name_is_refused(self):
        # Security B3: a lock file hard-linked to another name would make that other file writable.
        self.config()
        lock, other = self.root / 'light-3.lock', self.base / 'not-writable'
        other.write_text('')
        os.link(other, lock)
        found = sp.checkout([])
        with self.assertRaisesRegex(ValueError, 'refused writable path'):
            sp.policy('codex', self.home / '.codex', sp.configuration(), self.home, self.root, found, self.base / 'temporary')
        self.assert_refused()
        lock.unlink()  # a missing or single-name lock file is fine
        sp.policy('codex', self.home / '.codex', sp.configuration(), self.home, self.root, found, self.base / 'temporary')

    def test_a_folder_at_a_lock_name_is_refused(self):
        # Security B4: the runtime grants a subtree for each path, so a folder there would make its children writable.
        self.config()
        lock = self.root / 'heavy-intent.lock'
        lock.mkdir()
        found = sp.checkout([])
        with self.assertRaisesRegex(ValueError, 'refused writable path'):
            sp.policy('codex', self.home / '.codex', sp.configuration(), self.home, self.root, found, self.base / 'temporary')
        self.assert_refused()
        lock.rmdir()
        sp.policy('codex', self.home / '.codex', sp.configuration(), self.home, self.root, found, self.base / 'temporary')

    def test_a_missing_lock_name_is_created_as_a_file_and_nothing_below_a_lock_name_is_writable(self):
        # Security B4 (round 3): the runtime's subtree grant must never become a folder's, so a missing name is
        # created as a private regular file, and `<name>/*` keeps the file writable but denies replacing it.
        self.config()
        names = ('heavy.lock', 'heavy-2.lock', 'heavy-intent.lock', *('light-%d.lock' % index for index in range(1, 7)))
        for name in names:
            with contextlib.suppress(FileNotFoundError):
                (self.root / name).unlink()
        policy = sp.policy('codex', self.home / '.codex', sp.configuration(), self.home, self.root, sp.checkout([]),
                           self.base / 'temporary')
        for name in names:
            info = os.lstat(self.root / name)
            self.assertTrue(stat.S_ISREG(info.st_mode), name)
            self.assertEqual((info.st_nlink, stat.S_IMODE(info.st_mode), info.st_uid), (1, 0o600, os.getuid()), name)
            self.assertIn(str(self.root / name), policy['filesystem']['allowWrite'])
            self.assertIn(str(self.root / name / '*'), policy['filesystem']['denyWrite'])
            self.assertNotIn(str(self.root / name / '**'), policy['filesystem']['denyWrite'])

    def test_a_checkout_that_names_another_repositorys_git_folder_is_refused(self):
        self.config()
        self.git('init', '-q', str(self.base / 'other'))
        (self.worktree / '.git').write_text(f'gitdir: {self.base}/other/.git/worktrees/task\n')
        self.assert_refused()

    def test_a_start_outside_a_repository_names_no_checkout_and_the_fix(self):
        self.config()
        plain = self.base / 'plain'
        plain.mkdir()
        self.assert_refused(str(self.bin / 'codex'), 'exec', '-C', str(plain), cause='no checkout')
        os.chdir(plain)
        self.assert_refused(cause='no checkout')
        line = sp.refusal('no checkout')
        self.assertIn("start the run from inside the repository's checkout", line)
        self.assertNotIn('doctor', line)

    def test_a_worktree_whose_git_folder_is_missing_is_named_and_another_failure_keeps_its_cause(self):
        self.config()
        link = self.worktree / '.git'
        known = link.read_text()
        healthy = Path(known.strip()[8:])
        for name in (self.base / 'old-home/repo/.git/worktrees/task', healthy.with_name('gone')):
            with self.subTest(name=name.name):
                link.write_text(f'gitdir: {name}\n')
                self.assert_refused(cause='missing Git folder')
        os.chdir(self.main)
        self.assert_refused(str(self.bin / 'codex'), 'exec', '-C', str(self.worktree), cause='missing Git folder')
        self.assert_refused(str(self.bin / 'codex'), 'exec', '-C', str(self.base / 'nowhere'), cause='unknown')
        os.chdir(self.worktree)
        for text in ('not a git file\n', f'gitdir: {self.base}/old-home/repo/.git/modules/task\n'):
            link.write_text(text)
            self.assert_refused(cause='unknown')
        link.write_text(known)
        (healthy / 'commondir').rename(healthy / 'kept')
        self.assert_refused(cause='unknown')
        (healthy / 'kept').rename(healthy / 'commondir')
        self.assertIn(str(self.worktree), self.policy()['filesystem']['allowWrite'])
        self.assertIn('git worktree repair', sp.refusal('missing Git folder'))

    def test_git_worktree_repair_ends_the_refusal_after_the_repository_moved(self):
        self.config()
        moved = self.base / 'moved'
        self.main.rename(moved)
        self.assert_refused(cause='missing Git folder')
        self.git('-C', str(moved), 'worktree', 'repair', str(self.worktree))
        self.assertIn(str(self.worktree), self.policy()['filesystem']['allowWrite'])

    def test_a_run_outside_a_checkout_or_pointed_at_another_is_not_wrapped(self):
        self.config()
        self.assert_refused(str(self.bin / 'codex'), 'exec', '-s', 'read-only', '-C', str(self.main))
        self.assertIn(str(self.worktree), self.policy(
            str(self.bin / 'codex'), 'exec', '-C', str(self.worktree))['filesystem']['allowWrite'])
        os.chdir(self.base)
        self.assert_refused()

    def test_the_refusal_names_another_checkout_and_says_where_to_start(self):
        self.config()
        self.assert_refused(str(self.bin / 'codex'), 'exec', '-C', str(self.main), cause='another checkout')
        self.assertEqual(sp.refusal('another checkout'), sp.UNAVAILABLE + ' (cause: another checkout); '
                         'start the run from inside the checkout it works on')

    def test_the_refusal_names_an_srt_failure_and_does_not_offer_the_off_switch(self):
        self.config()
        (self.base / 'refuse').write_text('')
        self.assert_refused(cause='policy refused')
        (self.base / 'refuse').unlink()
        (self.base / 'version').write_text('0.0.84')
        self.assert_refused(cause='srt changed')
        self.assertEqual(sp.refusal('srt changed'), sp.UNAVAILABLE + ' (cause: srt changed); '
                         'do not turn the sandbox off: report this line to the user, who can run /setup doctor')

    def test_an_error_outside_the_closed_set_gives_the_cause_unknown_and_none_of_its_text(self):
        self.config()
        for error in (ValueError(f'{self.base}/secret path'), OSError('a token'), RuntimeError('another checkout')):
            with self.subTest(error=error), mock.patch.object(sp, 'checkout', side_effect=error):
                self.assert_refused(cause='unknown')

    def test_the_cause_is_taken_from_the_closed_set_only(self):
        self.assertEqual(sp.Unavailable('/home/x').cause, 'unknown')
        self.assertEqual(sp.Unavailable().cause, 'unknown')
        for cause in sp.CAUSES:
            self.assertEqual(sp.Unavailable(cause).cause, cause)
            self.assertNotIn('FNL_SHARED_SANDBOX', sp.refusal(cause))
        self.assertEqual(sp.cause_of(ValueError('another checkout')), 'another checkout')
        self.assertEqual(sp.cause_of(KeyError('another checkout')), 'unknown')
        self.assertEqual(sp.refusal('/home/x'), sp.refusal('unknown'))

    def test_the_antigravity_desktop_transport_is_refused_while_on_and_unchanged_while_off(self):
        node, companion, desktop, cli = [str(self.bin / 'node'), *(
            str(self.agybird / name) for name in ('companion.mjs', 'desktop.mjs', 'agybird.mjs'))]
        commands = ([node, companion, 'task', '--via', 'desktop', 'the task'],
                    [node, desktop, '--category', 'code', '--mode', 'read'],
                    [desktop, '--mode', 'read'],
                    ['/usr/bin/perl', '-e', 'exec @ARGV', node, desktop, '--mode', 'read'],
                    [companion, 'task', '--via=desktop', '--', '--via', 'cli'],
                    # These name no transport or both, or are not agybird, so they could start either.
                    [node, companion, 'task', '--mode', 'read'], [companion, '--via', 'cli', '--via=desktop'],
                    [companion, '--via', 'auto'], [node, cli, '--via', 'desktop'],
                    [str(self.bin / 'runner'), '--via', 'desktop'], [node],
                    [str(self.bin / 'runner'), cli], [node, '-r', cli])
        for change, result in ((lambda: None, (3, '')), (self.config, (125, 'delegate_env: refused\n'))):
            change()
            for command in commands:
                with self.subTest(command=command, result=result):
                    self.assertEqual(self.run_wrapper(*command, family='antigravity'), result)
        self.assertEqual(self.rows('srt'), [])
        # A timer's own `--` does not end the runner's options.
        with self.assertRaises(ValueError):
            sp.covers('antigravity', ['timeout', '--', '60', companion, '--via', 'desktop'])
        self.assertTrue(sp.covers('antigravity', ['timeout', '--', '60', companion, '--via', 'cli', '--', '--via', 'desktop']))

    def test_only_the_confirmed_desktop_command_starts_outside_the_sandbox(self):
        node, desktop = str(self.bin / 'node'), str(self.agybird / 'desktop.mjs')
        self.config(f'- Antigravity desktop: {node}, {desktop}\n')
        command = [node, desktop, '--mode', 'read', 'the task']
        self.assertEqual(self.run_wrapper(*command, family='antigravity'), (3, ''))
        self.assertEqual(self.rows('agent')[-1]['argv'], command)
        link = self.base / 'node-link'
        link.symlink_to(node)
        for other in (['/usr/bin/perl', '-e', 'exec @ARGV', *command], ['timeout', '60', *command],
                      ['/usr/bin/env', *command], [desktop, '--mode', 'read'], ['node', *command[1:]],
                      [str(link), *command[1:]], [node, '--import=x', *command[1:]],
                      [node, str(self.agybird / 'companion.mjs'), 'task', '--via', 'desktop'],
                      [node, desktop + '/../desktop.mjs']):
            with self.subTest(command=other):
                before = self.rows('agent')
                self.assertEqual(self.run_wrapper(*other, family='antigravity'), (125, 'delegate_env: refused\n'))
                self.assertEqual(self.rows('agent'), before)
        self.assertEqual(self.rows('srt'), [])
        # The same command is an ordinary covered run for another family.
        code, line = self.run_wrapper(*command, family='codex')
        self.assertEqual(code, 125)
        self.assert_line(line)
        with mock.patch.object(sp, 'PLATFORMS', ()):
            self.assert_refused(*command, family='antigravity')

    def test_the_confirmed_desktop_command_gets_only_the_basic_variables(self):
        node, desktop = str(self.bin / 'node'), str(self.agybird / 'desktop.mjs')
        self.config(f'- Antigravity desktop: {node}, {desktop}\n',
                    before='## Delegate environment\n- antigravity: AGYBIRD_DESKTOP_BRIDGE\n\n')
        self.source['AGYBIRD_DESKTOP_BRIDGE'] = str(self.worktree / 'bridge.mjs')
        names = lambda *command: (self.run_wrapper(*command, family='antigravity'), self.rows('agent')[-1]['names'])[1]
        self.assertNotIn('AGYBIRD_DESKTOP_BRIDGE', names(node, desktop))
        self.assertIn('AGYBIRD_DESKTOP_BRIDGE', names(str(self.bin / 'agy')))

    def test_a_desktop_command_an_earlier_run_could_have_rewritten_is_refused(self):
        node, desktop = self.bin / 'node', self.agybird / 'desktop.mjs'
        line = f'- Antigravity desktop: {node}, {desktop}\n'
        command = [str(node), str(desktop)]
        self.config(line)
        self.assertEqual(self.run_wrapper(*command, family='antigravity'), (3, ''))
        # The folder the script imports from, and the Node folder, as another run's writable folder.
        for folder in (self.agybird / 'lib', self.agybird.parent, self.bin):
            with self.subTest(folder=folder):
                self.config(line + f'- Extra writable: {folder}\n')
                self.assert_refused(*command, family='antigravity')
        self.config(line)
        git = self.bin / 'git'
        self.script(git, '#!{python}\n')
        for path, mode in ((desktop, 0o775), (desktop, 0o757), (node, 0o757), (node, 0o775), (git, 0o775),
                           (self.bin, 0o775), (self.agybird, 0o777)):
            with self.subTest(path=path, mode=oct(mode)):
                path.chmod(mode)
                self.assert_refused(*command, family='antigravity')
                path.chmod(0o755)
        for repository in (self.agybird.parent, self.bin):
            (repository / '.git').mkdir()
            self.assert_refused(*command, family='antigravity')
            (repository / '.git').rmdir()
        # `git`, which the script starts by name.
        planted = self.worktree / 'bin'
        self.source['PATH'] = f'{planted}:{self.source["PATH"]}'
        self.assert_refused(*command, family='antigravity')
        self.source['PATH'] = self.source['PATH'].split(':', 1)[1]
        moved = desktop.with_name('moved.mjs')
        desktop.rename(moved)
        desktop.symlink_to(moved)
        self.assert_refused(*command, family='antigravity')

    def test_code_a_recorded_script_loads_is_checked_too(self):
        desktop = self.agybird / 'desktop.mjs'
        self.config(f'- Antigravity desktop: {self.bin}/node, {desktop}\n')
        outside = self.base / 'elsewhere.mjs'
        outside.write_text('')
        for folder, run in ((self.agybird / 'lib', lambda: self.assert_refused(str(self.bin / 'node'), str(desktop),
                                                                              family='antigravity')),
                            (self.srt.parent / 'lib', self.assert_refused)):
            folder.mkdir()
            module = folder / 'module.mjs'
            module.write_text('')
            for change in (lambda: module.chmod(0o664), lambda: folder.chmod(0o775),
                           lambda: (module.unlink(), module.symlink_to(outside))):
                with self.subTest(folder=folder):
                    change()
                    run()
                    folder.chmod(0o755)
                    if not module.is_symlink():
                        module.chmod(0o644)
            # A link that leaves the folder and comes back.
            hop = self.base / 'hop'
            hop.unlink(missing_ok=True)
            hop.symlink_to(folder.parent / ('srt' if folder.parent == self.srt.parent else 'desktop.mjs'))
            module.unlink()
            module.symlink_to(hop)
            run()
            module.unlink()
            module.symlink_to(folder.parent / ('srt' if folder.parent == self.srt.parent else 'desktop.mjs'))
        self.assertEqual(self.run_wrapper(str(self.bin / 'node'), str(desktop), family='antigravity'), (3, ''))
        self.policy()

    def test_every_link_on_the_way_to_a_program_counts(self):
        self.config()
        real = self.source['PATH']
        shared = self.base / 'shared'
        shared.mkdir()
        (shared / 'bin').symlink_to(self.bin)
        (self.base / 'alias').symlink_to(shared / 'bin')
        self.source['PATH'] = f'{self.base}/alias:{real}'
        self.policy()
        # The link in the middle lies where a run can write, though both ends do not.
        self.config(f'- Extra writable: {shared}\n')
        self.assert_refused()
        self.config()
        # A root-owned shared folder, as /tmp is: another user's link, and a name that is still free.
        lstat, owner = os.lstat, [os.getuid()]

        def seen(path, **kwargs):
            info = lstat(path, **kwargs)
            fields = list(info)
            if Path(path) == shared:
                fields[0], fields[4] = stat.S_IFDIR | 0o1777, 0
            elif Path(path) == shared / 'bin':
                fields[4] = owner[0]
            return os.stat_result(fields)
        with mock.patch.object(sp.os, 'lstat', side_effect=seen):
            reached = sp.steps(f'{self.base}/alias')
            self.assertEqual([item for item in reached if item in (f'{self.base}/alias', f'{shared}/bin')],
                             [f'{self.base}/alias', f'{shared}/bin'])
            self.assertEqual(reached[-1], str(self.bin))
            owner[0] += 1
            with self.assertRaises(ValueError):
                sp.steps(f'{self.base}/alias')
            (shared / 'own').mkdir()
            (self.base / 'hop').symlink_to('shared/own/../free')
            # A free name in it, the same after a `..`, and the shared folder itself as the place to search.
            for path in (f'{shared}/free/bin', f'{shared}/own/../free/bin', f'{self.base}/hop', str(shared)):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    sp.steps(path)
            sp.steps(f'{shared}/own')
            # A script straight in it: others can add what the script loads.
            script = shared / 'srt'
            self.script(script, '#!{python}\n')
            with self.assertRaisesRegex(ValueError, 'add a name'):
                sp.check_file(script, shared, [])
        self.assertEqual(sp.steps(f'{shared}/free/bin')[-1], f'{shared}/free/bin')

    def test_a_link_of_another_user_in_a_code_folder_is_refused(self):
        folder = self.base / 'package'
        folder.mkdir()
        (folder / 'real.mjs').write_text('')
        link = folder / 'module.mjs'
        link.symlink_to('real.mjs')
        sp.check_tree(folder)
        lstat = os.lstat

        def seen(path, **kwargs):
            fields = list(lstat(path, **kwargs))
            if Path(path) == link:
                fields[4] = os.getuid() + 1
            return os.stat_result(fields)
        with mock.patch.object(sp.os, 'lstat', side_effect=seen), self.assertRaises(ValueError):
            sp.check_tree(folder)

    def test_a_folder_left_again_with_dots_still_counts(self):
        (self.base / 'run/sub').mkdir(parents=True)
        self.source['PATH'] = f'{self.base}/run/sub/../../bin:{self.source["PATH"]}'
        self.config()
        self.policy()
        self.config(f'- Extra writable: {self.base}/run\n')
        self.assert_refused()

    def test_a_program_another_familys_run_could_plant_is_not_run(self):
        self.config()
        for folder in (self.home / '.claude/cache', self.home / '.gemini/antigravity-cli/cache', self.root / 'logs'):
            with self.subTest(folder=folder):
                path = self.source['PATH']
                self.source['PATH'] = f'{folder}/bin:{path}'
                self.assert_refused()
                self.source['PATH'] = path

    def test_the_antigravity_cli_runners_are_wrapped_and_zcode_is_not(self):
        self.config()
        node = str(self.bin / 'node')
        self.assertEqual(self.run_wrapper(str(self.bin / 'runner'), family='zcode'), (3, ''))
        self.assertEqual(self.rows('srt'), [])
        for command in ([node, str(self.agybird / 'companion.mjs'), 'task', '--via', 'cli'],
                        [node, str(self.agybird / 'agybird.mjs'), '--category', 'code', '--mode', 'write'],
                        [str(self.agybird / 'agybird.mjs'), '--mode', 'read']):
            with self.subTest(command=command):
                self.policy(*command, family='antigravity')

    # 7. Load guard

    def test_routed_programs_run_inside_srt_with_an_argument_id(self):
        # Permit the system temporary ancestors while checking the synthetic files.
        ancestors = {(info.st_dev, info.st_ino) for info in (path.stat() for path in self.base.parents)
                     if info.st_mode & 0o022}
        original_fstat = os.fstat
        original_excluded = quota_probe.excluded
        original_checked_path = quota_probe.checked_path
        interpreter = Path(sys.executable).resolve()

        def fstat(fd):
            info = original_fstat(fd)
            if stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) in ancestors:
                fields = list(info)
                fields[0] &= ~0o022
                return os.stat_result(fields)
            return info

        def excluded(path):
            if Path(path) != interpreter and self.bin not in Path(path).parents:
                original_excluded(path)

        def checked_path(path, **kwargs):
            # The fake agents use this runner's Python, which may be installed group-writable.
            if Path(path) == interpreter and not kwargs.get('directory') and not kwargs.get('owner'):
                return b''
            return original_checked_path(path, **kwargs)

        for obj, attr, handler in ((quota_probe, 'excluded', excluded), (os, 'fstat', fstat),
                                   (quota_probe, 'checked_path', checked_path)):
            patch = mock.patch.object(obj, attr, side_effect=handler)
            patch.start()
            self.addCleanup(patch.stop)

        self.source.pop('FNL_DISPATCH_ID')
        self.config(before='## Quota probe\n- Quota probe: on\n- Date: 2026-12-08\n- Agents: codex, agy\n\n')
        for family, name, args in [('codex', 'codex', ['exec', BYPASS]),
                                   ('antigravity', 'agy', ['-p', 'brief', AGY_SKIP_PERMISSIONS])]:
            with self.subTest(family=family):
                start = dict(event='start', id=DISPATCH, agent=family, model='synthetic')
                self.ledger.write_text(json.dumps(start) + '\n')
                command = [str(self.bin / name), *args, '--model', 'synthetic']
                other = self.bin / ('agy' if family == 'codex' else 'codex')
                self.assertEqual(self.run_wrapper(str(other), *command[1:], family=family,
                                                  supervision=['--dispatch-id', DISPATCH], routed=True),
                                 (125, 'delegate_env: refused: the child command must start with the '
                                       'family program found on PATH\n'))
                self.assertEqual(self.run_wrapper(*command, family=family, supervision=['--dispatch-id', DISPATCH],
                                                  routed=True), (3, PROJECT_SETTINGS_NOTICE))
                self.assertEqual(self.rows('srt')[-1]['args'][-len(command):], command)
                self.assertIn('FNL_DISPATCH_ID', self.rows('agent')[-1]['names'])
                ended = json.loads(self.ledger.read_text().splitlines()[-1])
                self.assertEqual((ended['event'], ended['id'], ended['exit']), ('ended', DISPATCH, 3))

    def test_hard_cap_stops_the_srt_group_without_the_load_guard(self):
        self.check_stopped_group(capped=True)

    def test_hard_cap_survives_an_unavailable_load_sample(self):
        self.check_stopped_group(capped=True, broken_guard=True)

    def test_the_load_guard_stops_the_srt_process_group(self):
        self.check_stopped_group(capped=False)

    def check_stopped_group(self, capped, broken_guard=False):
        ready = self.base / 'ready'
        self.script(self.bin / 'codex', '#!{python}\nimport time\nopen({here!r} + "/ready", "w").close()\ntime.sleep(30)\n')
        self.config(before='' if capped and not broken_guard else '## Heavy jobs\n- Load guard: on\n- Load guard limit: 3\n- Load guard minutes: 1\n\n')
        now, children, signals = [0], [], []
        popen, killpg = subprocess.Popen, os.killpg

        def spawn(argv, **kwargs):
            if argv[0] == '/usr/bin/caffeinate':
                raise OSError('optional helper unavailable')
            child = popen(argv, **kwargs)
            if not kwargs.get('start_new_session'):
                return child  # a probe
            children.append((argv, child))
            self.addCleanup(child.wait, 5)
            self.addCleanup(child.kill)
            deadline = time.monotonic() + 10
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(ready.exists())
            real_wait = child.wait

            def wait(timeout=None):
                if timeout is not None:
                    now[0] += timeout
                    raise subprocess.TimeoutExpired(argv, timeout)
                return real_wait(5)
            child.wait = wait
            return child

        def send(group, number):
            signals.append((group, number))
            return killpg(group, number)

        clock = mock.Mock(monotonic=lambda: now[0])
        with mock.patch.object(delegate_env, 'time', clock), \
                mock.patch.object(os, 'getloadavg', return_value=(9, 9, 9),
                                  side_effect=OSError('unavailable') if broken_guard else None), \
                mock.patch.object(agent_processes, 'group_load', side_effect=lambda pid: (90, 10)), \
                mock.patch.object(delegate_env.subprocess, 'Popen', side_effect=spawn), \
                mock.patch.object(os, 'killpg', side_effect=send):
            code, error = self.run_wrapper(*self.codex(), supervision=['--hard-cap-minutes', '1'] if capped else [])
        (argv, child), = children
        self.assertEqual(argv[:2], [str(self.srt), '--settings'])
        self.assertEqual((code, error), (124 if capped else 1, PROJECT_SETTINGS_NOTICE))
        if capped:
            self.assertEqual(now[0], 60)
            clock.sleep.assert_called_once_with(10)
        self.assertEqual(signals, [(child.pid, signal.SIGTERM), (child.pid, signal.SIGKILL)])
        self.assertEqual(json.loads(self.ledger.read_text().splitlines()[-1])['exit'], 'hard_cap' if capped else 'load_guard')
        self.assert_clean()

    # 9. The ended line

    def test_the_ended_line_is_the_same_wrapped_and_unwrapped(self):
        self.run_wrapper(*self.codex())
        self.config()
        self.run_wrapper(*self.codex())
        plain, wrapped = [json.loads(line) for line in self.ledger.read_text().splitlines()[1:]]
        for row in (plain, wrapped):
            row.pop('ts')
        self.assertEqual(plain, {'event': 'ended', 'id': DISPATCH, 'exit': 3})
        self.assertEqual(wrapped, plain)


class SystemFolderOnPathTest(unittest.TestCase):
    """macOS's own Cryptexes folder is open to every user at the mode level, while SIP refuses writes to it."""
    FOLDER_MODE = stat.S_IFDIR | 0o777

    def lookup(self, path, folder, mode=FOLDER_MODE, owner=0, writable=False, platform='darwin'):
        """Run `steps` over a made-up tree in which every folder on the way is root-owned and closed, except `folder`."""
        modes = {str(parent): (stat.S_IFDIR | 0o755, 0, 0) for parent in Path(path).parents}
        modes[str(Path(path))] = (stat.S_IFDIR | 0o755, 0, 0)
        modes[folder] = (mode, owner, 0)

        def fake_lstat(item, **kwargs):
            kind, uid, gid = modes[str(item)]
            return os.stat_result((kind, 1, 1, 1, uid, gid, 0, 0, 0, 0))
        with mock.patch.object(sp.os, 'lstat', side_effect=fake_lstat), \
                mock.patch.object(sp.os, 'access', return_value=writable), \
                mock.patch.object(sp.sys, 'platform', platform):
            return sp.steps(path)

    def test_the_cryptexes_folder_on_the_search_path_is_accepted(self):
        folder = '/System/Volumes/Preboot/Cryptexes'
        self.assertEqual(self.lookup(f'{folder}/App/usr/bin', folder)[-1], f'{folder}/App/usr/bin')

    def test_the_short_cryptexes_folder_is_accepted_too(self):
        folder = '/System/Cryptexes'
        self.assertEqual(self.lookup(f'{folder}/App/usr/bin', folder)[-1], f'{folder}/App/usr/bin')

    def test_the_same_mode_is_refused_elsewhere_under_system(self):
        for folder in ('/System/Volumes/Data/tools', '/System/Volumes/Data/System/Cryptexes', '/System/Library/Tools',
                       '/System/Volumes/Preboot/Cryptexes/Incoming', '/System/CryptexesOther'):
            with self.subTest(folder=folder), self.assertRaisesRegex(ValueError, 'another user can write it'):
                self.lookup(f'{folder}/usr/bin', folder)

    def test_the_same_mode_is_refused_outside_system(self):
        with self.assertRaisesRegex(ValueError, 'another user can write it'):
            self.lookup('/opt/cryptexes/App/usr/bin', '/opt/cryptexes')

    def test_the_same_mode_is_refused_when_access_says_writable(self):
        folder = '/System/Volumes/Preboot/Cryptexes'
        with self.assertRaisesRegex(ValueError, 'another user can write it'):
            self.lookup(f'{folder}/App/usr/bin', folder, writable=True)

    def test_the_same_mode_is_refused_when_the_owner_is_not_root(self):
        folder = '/System/Volumes/Preboot/Cryptexes'
        with self.assertRaisesRegex(ValueError, 'another user can write it'):
            self.lookup(f'{folder}/App/usr/bin', folder, owner=os.getuid() + 1)

    def test_the_same_mode_is_refused_on_linux(self):
        folder = '/System/Volumes/Preboot/Cryptexes'
        with self.assertRaisesRegex(ValueError, 'another user can write it'):
            self.lookup(f'{folder}/App/usr/bin', folder, platform='linux')

    @unittest.skipUnless(sys.platform == 'darwin' and os.path.isdir('/System/Cryptexes/App/usr/bin'),
                         'needs the macOS Cryptexes folder')
    def test_the_real_cryptexes_bin_folder_on_the_search_path_is_accepted(self):
        self.assertEqual(sp.steps('/System/Cryptexes/App/usr/bin')[-1], '/System/Volumes/Preboot/Cryptexes/App/usr/bin')


if __name__ == '__main__':
    unittest.main()
