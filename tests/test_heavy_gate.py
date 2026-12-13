"""Heavy-job gate and its installer (docs/specs/heavy-jobs.md part D): synthetic payloads, temporary homes only."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hook = load('heavy_gate_hook', ROOT / 'scripts/heavy_gate_hook.py')
setup = load('heavy_gate_setup', ROOT / 'skills/setup/scripts/heavy_gate_setup.py')

WRAPPED = 'python3 -I /abs/skills/delegate/scripts/heavy_run.py run --label t -- docker compose up --abort-on-container-exit'
DENIED = ['docker compose up', 'docker run --rm image', 'docker build .', 'docker buildx build .', 'docker-compose up',
          'playwright test', 'npx playwright test', 'pnpm exec playwright test', 'go test ./contract/...',
          'go test -run Integration ./integration/...', 'python3 -m unittest', 'python -m unittest discover -s tests',
          'python3 -m unittest tests.a tests.b tests.c', 'cd app && docker compose up', 'FOO=1 docker compose up',
          'echo start; docker compose up', 'docker compose up 2>&1 | tee log',
          WRAPPED + ' && docker compose down',
          # Three modules unwrapped stay heavy; the batch option elsewhere does not count as the wrapper.
          'python3 -m unittest tests.test_a tests.test_b tests.test_c',
          'python3 /abs/heavy_run.py status --batch && python3 -m unittest tests.test_a tests.test_b tests.test_c']
ALLOWED = [WRAPPED,
           'python3 -I /abs/scripts/run_env.py -- ' + WRAPPED,
           'FNL_DISPATCH_ID=d1 python3 -I /abs/scripts/run_env.py -- FNL_DISPATCH_ID=d1 ' + WRAPPED,
           '/abs/skills/delegate/scripts/heavy_run.py run -- docker compose up',
           './heavy_run.py run --label t --pass-env NAME --max-minutes 30 -- docker compose up',
           'cd app && python3 -I ../heavy_run.py run -- docker build .',
           # The batch form is an option of `run`, so the launch form is unchanged.
           'python3 -I /abs/heavy_run.py run --label t --batch --max-minutes-each 5 -- '
           'python3 -m unittest tests.test_a tests.test_b tests.test_c',
           'ls -la', 'docker ps', 'go test ./...', 'python3 -m unittest tests.test_a tests.test_b',
           'npx eslint .', 'git commit -m "docker compose up"', 'echo docker compose up',
           # Not classified with certainty: allowed.
           'cat <<EOF\ndocker compose up\nEOF', 'echo $(docker compose up)', '(docker compose up)',
           'env docker compose up', 'docker compose up "unclosed',
           # Comments, quoted and escaped separators are not operators (review of PR 384).
           '# start the db; docker compose up -d later', 'echo "&&" docker compose up', 'echo \\; docker build .',
           "echo 'a;b' docker compose up", 'docker compose up # comment',
           # Spec part B lists only `python3 -m unittest` and `python -m unittest`.
           'python3 -m unittest --durations 5 tests.a tests.b', 'python3.12 -m unittest', 'python3 -I -m unittest']


class GateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = account(self, Path(temp.name) / 'home')
        self.root = self.home / '.finolabs/vibecode'
        self.root.mkdir(parents=True, mode=0o700)
        env = mock.patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def host(self, text):
        (self.root / 'host.md').write_text(text)

    def run_hook(self, payload, raw=None):
        data = raw if raw is not None else json.dumps(payload).encode()
        written, real_write = [], os.write
        stdin = types.SimpleNamespace(buffer=io.BytesIO(data))

        def write(fd, b):  # capture stdout only; the metrics writer's own file writes pass through
            if fd != 1:
                return real_write(fd, b)
            written.append((fd, b))
            return len(b)
        with mock.patch.object(sys, 'stdin', stdin), \
                mock.patch.object(hook.os, 'write', side_effect=write), \
                mock.patch.object(hook.signal, 'alarm'), mock.patch.object(hook.signal, 'signal'), \
                mock.patch.object(hook.signal, 'setitimer') as self.timer:
            code = hook.main()
        self.assertEqual(code, 0)
        return b''.join(b for _, b in written)

    def bash(self, command):
        return self.run_hook({'tool_name': 'Bash', 'tool_input': {'command': command}})

    def test_denies_default_heavy_commands_when_on(self):
        self.host('# Host\n\n## Heavy jobs\n\n- Heavy-job gate: on\n- Load limit: 25\n')
        for command in DENIED:
            with self.subTest(command=command):
                out = self.bash(command)
                self.assertEqual(out, hook.MESSAGE)
                decision = json.loads(out)['hookSpecificOutput']
                self.assertEqual(decision['permissionDecision'], 'deny')
                self.assertIn('heavy_run.py', decision['permissionDecisionReason'])
                self.assertNotIn(command, out.decode())

    def test_allows_wrapped_and_unclassified_forms(self):
        self.host('## Heavy jobs\nHeavy-job gate: on\n')
        for command in ALLOWED:
            with self.subTest(command=command):
                self.assertEqual(self.bash(command), b'')

    def test_builtin_artificial_load_patterns_require_the_wrapper(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        for command in (
                "node -e 'while(true) {}'", "node --eval 'while (true) {}'", "node -e 'for(;;) {}'",
                "python3 -c 'while(True): pass'", "bash -c 'while :; do :; done'",
                'stress', 'stress-ng', '/usr/bin/yes', 'cpuburn',
                'for i in $(seq 11); do python3 -m unittest tests.test_x; done',
                "sh -c 'for i in $(seq 11); do python3 -m unittest tests.test_x; done'",
                'seq 11 | xargs -I{} pytest tests/test_x.py'):
            with self.subTest(command=command):
                self.assertEqual(self.bash(command), hook.MESSAGE)
        for command in (
                'python3 -m unittest tests.test_x', 'echo yes', "node app.js -e 'while(true) {}'",
                """node -e 'console.log("while(true)")'""",
                'for i in $(seq 10); do python3 -m unittest tests.test_x; done',
                'for i in $(seq 11); do echo pytest; done', 'seq 11',
                'python3 heavy_run.py run -- node -e "while (true) {}"'):
            with self.subTest(command=command):
                self.assertEqual(self.bash(command), b'')

    def test_gate_patterns_from_settings(self):
        from tests.settings_e2a_fixture import stored_settings
        self.host("## Heavy jobs\n- Heavy-job gate: off\n")
        gate = {"enabled": True, "commands": [["synthetic", "work"]]}
        with stored_settings(self.root, heavy_jobs={"gate": gate}):
            self.assertEqual(self.bash("synthetic work"), hook.MESSAGE)
            self.assertEqual(self.bash("docker compose up"), b"")

    def test_configured_patterns_replace_the_default_list(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n- Heavy command: pnpm test:e2e\n')
        self.assertEqual(self.bash('pnpm test:e2e --project web'), hook.MESSAGE)
        self.assertEqual(self.bash('/usr/local/bin/pnpm test:e2e'), hook.MESSAGE)
        self.assertEqual(self.bash('docker compose up'), b'')
        self.assertEqual(self.bash('python3 -I /abs/heavy_run.py run -- pnpm test:e2e'), b'')

    def test_allows_when_a_configured_pattern_cannot_be_read(self):
        for lines in ('- Heavy command: "unclosed\n', '- Heavy command:\n',
                      '- Heavy command: pnpm test:e2e\n- Heavy command: "unclosed\n'):
            with self.subTest(lines=lines):
                self.host('## Heavy jobs\n- Heavy-job gate: on\n' + lines)
                self.assertEqual(self.bash('docker compose up'), b'')
                self.assertEqual(self.bash('pnpm test:e2e'), b'')

    def test_allows_when_off_missing_or_unreadable(self):
        cases = {'gate off': '## Heavy jobs\n- Heavy-job gate: off\n',
                 'no gate line': '## Heavy jobs\n- Load limit: 25\n',
                 'other section': '## Other\n- Heavy-job gate: on\n## Heavy jobs\n'}
        for name, text in cases.items():
            with self.subTest(name):
                self.host(text)
                self.assertEqual(self.bash('docker compose up'), b'')
        (self.root / 'host.md').unlink()
        self.assertEqual(self.bash('docker compose up'), b'')
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        (self.root / 'host.md').chmod(0)
        self.addCleanup((self.root / 'host.md').chmod, 0o600)
        self.assertEqual(self.bash('docker compose up'), b'')

    def test_allows_when_the_data_root_is_unsafe(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        self.root.chmod(0o777)
        self.addCleanup(self.root.chmod, 0o700)
        self.assertEqual(self.bash('docker compose up'), b'')

    def test_env_off_disables(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        for value in ('off', 'OFF', '0', 'false', 'no'):
            with self.subTest(value), mock.patch.dict(os.environ, {'FNL_HEAVY_GATE': value}):
                self.assertEqual(self.bash('docker compose up'), b'')

    def test_allows_malformed_input_and_other_tools(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        for raw in (b'', b'not json', b'[]', b'{"tool_name": "Bash"}', b'{"tool_name": "Bash", "tool_input": []}',
                    b'{"tool_name": "Bash", "tool_input": {"command": 7}}', b'\xff\xfe',
                    b'{"tool_name":"Bash","tool_input":{"command":"docker compose up"}}' + b' ' * hook.INPUT_LIMIT):
            with self.subTest(raw=raw[:40]):
                self.assertEqual(self.run_hook(None, raw=raw), b'')
        for tool in ('Monitor', 'Write', 'Edit', 'Read', 'AskUserQuestion', 'bash'):
            with self.subTest(tool=tool):
                self.assertEqual(self.run_hook({'tool_name': tool, 'tool_input': {'command': 'docker compose up'}}), b'')

    def test_writes_no_file(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        before = sorted(p for p in self.home.rglob('*'))
        self.bash('docker compose up')
        self.bash('ls')
        self.assertEqual(sorted(p for p in self.home.rglob('*')), before)

    # Metric 4 (docs/specs/dashboard-metrics.md, "Gate denials"): one fixed event per denial, with consent only.

    def metrics(self):
        if str(ROOT / 'scripts') not in sys.path:
            sys.path.insert(0, str(ROOT / 'scripts'))
        import fnl_metrics
        return fnl_metrics

    def snapshot(self):
        return {p: (p.read_bytes() if p.is_file() else None) for p in self.home.rglob('*')}

    def events(self):
        return [json.loads(line) for path in sorted((self.root / 'state').glob('events-*.jsonl'))
                for line in path.read_text().splitlines() if line]

    def test_writes_no_file_with_consent_and_metrics_off(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        self.metrics().write_consent(90)
        before = self.snapshot()
        for value in ('off', 'OFF', 'Off'):
            with self.subTest(value=value), mock.patch.dict(os.environ, {'FNL_METRICS': value}):
                self.assertEqual(self.bash('docker compose up'), hook.MESSAGE)
                self.assertEqual(self.bash('ls'), b'')
        self.assertEqual(self.snapshot(), before)

    def test_with_consent_a_denial_writes_one_fixed_line_and_nothing_else(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        self.metrics().write_consent(90)
        before = self.snapshot()
        self.assertEqual(self.bash('ls zzmarkerzz'), b'')
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.bash('docker compose up zzmarkerzz'), hook.MESSAGE)
        after = self.snapshot()
        changed = {p for p in after if before.get(p, b'') != after[p]}
        self.assertEqual(len(changed), 1)
        month = changed.pop()
        self.assertRegex(month.name, r'^events-\d{4}-\d{2}\.jsonl$')
        self.assertNotIn(b'zzmarkerzz', month.read_bytes())
        [event] = self.events()
        self.assertEqual({k: v for k, v in event.items() if k != 'ts'},
                         {'event': 'heavy_job', 'sid': 'cli', 'repo': '00000000', 'outcome': 'denied',
                          'result': 'gate', 'last_wait': 'none', 'wait_s': 0, 'run_s': None, 'queue': None})
        bound = self.timer.call_args.args
        self.assertEqual(bound[0], hook.signal.ITIMER_REAL)
        self.assertTrue(0 < bound[1] <= 0.3)

    def test_a_recording_that_raises_keeps_the_denial(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        self.metrics().write_consent(90)
        with mock.patch.object(self.metrics(), 'record_gate_denial', side_effect=RuntimeError('boom')):
            self.assertEqual(self.bash('docker compose up'), hook.MESSAGE)
        self.assertEqual(self.events(), [])

    def test_a_recording_that_stalls_past_the_bound_keeps_the_denial(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        self.metrics().write_consent(90)
        code = ('import importlib.util, sys, time, unittest; sys.path.insert(0, %r); '
                'from tests.data_root_fixture import account; account(unittest.TestCase(), %r); '
                'sys.path.insert(0, %r); import fnl_metrics; '
                'fnl_metrics.record_gate_denial = lambda: time.sleep(5); '
                'spec = importlib.util.spec_from_file_location("gate", %r); '
                'gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate); '
                'raise SystemExit(gate.main())'
                % (str(ROOT), str(self.home), str(ROOT / 'scripts'), str(ROOT / 'scripts/heavy_gate_hook.py')))
        payload = json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'docker compose up'}}).encode()
        import subprocess
        import time
        started = time.monotonic()
        done = subprocess.run([sys.executable, '-c', code], input=payload, capture_output=True, timeout=30,
                              env={'PATH': os.environ.get('PATH', '')}, cwd=str(ROOT))
        self.assertLess(time.monotonic() - started, 4.5)
        self.assertEqual((done.returncode, done.stdout), (0, hook.MESSAGE))
        self.assertEqual(self.events(), [])

    def test_no_time_left_in_the_budget_records_nothing(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        self.metrics().write_consent(90)
        ticks = iter([0.0])
        with mock.patch.object(hook.time, 'monotonic', side_effect=lambda: next(ticks, 2.5)), \
                mock.patch.object(self.metrics(), 'record_gate_denial', side_effect=AssertionError('recorded')):
            self.assertEqual(self.bash('docker compose up'), hook.MESSAGE)
        self.timer.assert_not_called()
        self.assertEqual(self.events(), [])

    def test_a_classification_failure_allows_and_records_nothing(self):
        self.host('## Heavy jobs\n- Heavy-job gate: on\n')
        self.metrics().write_consent(90)
        before = self.snapshot()
        self.assertEqual(self.bash('env docker compose up'), b'')
        with mock.patch.object(hook, 'decide', side_effect=RuntimeError('boom')):
            self.assertEqual(self.bash('docker compose up'), b'')
        self.assertEqual(self.snapshot(), before)


def setup_hook_message():
    return hook.MESSAGE


class SetupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = account(self, Path(temp.name) / 'home')
        self.root = self.home / '.finolabs/vibecode'
        self.root.mkdir(parents=True, mode=0o700)
        self.host = self.root / 'host.md'
        self.host.write_text('# Host\n\n## Heavy jobs\n\n- Load limit: 25\n\n## Other\nKeep: yes\n')
        self.claude = self.home / '.claude'
        self.claude.mkdir(mode=0o700)
        self.settings = self.claude / 'settings.json'
        self.other = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'other-hook'}]}
        self.settings.write_text(json.dumps({'model': 'x', 'hooks': {'PreToolUse': [self.other]}}))
        self.settings.chmod(0o600)
        # An installed copy outside any git work tree.
        self.plugin = self.home / "plugin with ' quote"
        (self.plugin / 'scripts').mkdir(parents=True)
        script = self.plugin / 'scripts' / setup.HOOK
        script.write_bytes((ROOT / 'scripts' / setup.HOOK).read_bytes())
        script.chmod(0o644)
        for name in ('launch_hook.sh', 'data_root.py', 'artificial_load.py', 'settings.py', 'run_env.py', 'git_metadata.py'):
            (self.plugin / 'scripts' / name).write_bytes((ROOT / 'scripts' / name).read_bytes())
        (self.plugin / 'scripts/launch_hook.sh').chmod(0o755)
        patch = mock.patch.object(setup, '__file__', str(self.plugin / 'skills/setup/scripts/heavy_gate_setup.py'))
        patch.start()
        self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def preview(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, 'argv', ['heavy_gate_setup.py', 'preview', *args]), contextlib.redirect_stdout(out):
            self.assertEqual(setup.main(), 0)
        return out.getvalue(), out.getvalue().rsplit('Digest: ', 1)[1].strip()

    def apply(self, value, yes=True):
        err = io.StringIO()
        argv = ['heavy_gate_setup.py', 'apply', '--digest', value] + (['--yes'] if yes else [])
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            return setup.main(), err.getvalue()

    def groups(self):
        return json.loads(self.settings.read_text()).get('hooks', {}).get('PreToolUse', [])

    def test_installed_gate_receives_native_tool_identity_and_continues_on_failure(self):
        _, digest = self.preview('--on')
        self.assertEqual(self.apply(digest)[0], 0)
        group = self.groups()[1]
        self.assertEqual(group['matcher'], 'Bash|Monitor')
        [handler] = group['hooks']
        self.assertEqual(handler['command'], str(self.plugin / 'scripts/launch_hook.sh'))
        self.assertEqual(handler['args'], [str(self.plugin / 'scripts' / setup.HOOK)])
        self.assertEqual(handler['onFailure'], 'continue')

    def test_setup_replaces_the_previous_shell_group_only(self):
        script = shlex.quote(str(self.home / "older install" / "scripts" / setup.HOOK))
        legacy = f'[ -f {script} ] && python3 -I {script}; exit 0'
        old = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': legacy, 'timeout': 5}]}
        other = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'echo ' + script}]}
        self.settings.write_text(json.dumps({'hooks': {'PreToolUse': [self.other, old, other]}}))
        _, digest = self.preview('--on')
        self.assertEqual(self.apply(digest)[0], 0)
        self.assertEqual(self.groups()[:-1], [self.other, other])
        self.assertIn('args', self.groups()[-1]['hooks'][0])

    def test_converted_preview_rejects_rebuilt_native_group_drift_and_hides_other_areas(self):
        machine = self.root / 'settings.json'
        machine.write_text('{"schema":1,"converted":"2026-11-01","reach":{"codex":{"claude":"private-content"}}}')
        machine.chmod(0o600)
        shown, token = self.preview('--on')
        self.assertNotIn('private-content', shown)
        before = self.settings.read_bytes(), self.host.read_bytes(), machine.read_bytes()
        transform = setup.settings_change
        with mock.patch.object(setup, 'settings_change', side_effect=lambda *args: transform(*args) + b' '):
            code, error = self.apply(token)
        self.assertEqual(code, 1)
        self.assertIn('preview stale', error)
        self.assertEqual((self.settings.read_bytes(), self.host.read_bytes(), machine.read_bytes()), before)
        self.assertFalse(list(self.claude.glob('settings.json.bak-*')))

    def test_preview_is_a_dry_run(self):
        before = (self.settings.read_bytes(), self.host.read_bytes())
        text, value = self.preview('--on')
        self.assertRegex(value, r'^[0-9a-f]{64}$')
        self.assertIn('heavy_gate_hook.py', text)
        self.assertNotIn('other-hook', text)
        self.assertEqual((self.settings.read_bytes(), self.host.read_bytes()), before)
        self.assertEqual(list(self.claude.glob('settings.json.bak-*')), [])

    def test_on_then_remove(self):
        original = self.settings.read_bytes()
        _, value = self.preview('--on')
        self.assertEqual(self.apply(value)[0], 0)
        groups = self.groups()
        self.assertEqual(groups[0], self.other)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[1]['hooks'][0]['args'][-1], str(self.plugin / 'scripts' / setup.HOOK))
        self.assertEqual(json.loads(self.settings.read_text())['model'], 'x')
        self.assertIn('## Heavy jobs\n\n- Heavy-job gate: on\n- Load limit: 25\n\n## Other\nKeep: yes\n', self.host.read_text())
        backups = list(self.claude.glob('settings.json.bak-*'))
        self.assertEqual([b.read_bytes() for b in backups], [original])
        # Installing again is idempotent: one gate group only.
        _, value = self.preview('--on')
        self.assertEqual(self.apply(value)[0], 0)
        self.assertEqual(len(self.groups()), 2)
        _, value = self.preview('--remove')
        self.assertEqual(self.apply(value)[0], 0)
        self.assertEqual(self.groups(), [self.other])
        self.assertIn('- Heavy-job gate: off\n', self.host.read_text())
        self.assertEqual(self.host.read_text().count('Heavy-job gate'), 1)

    def test_hook_command_allows_when_its_copy_is_gone(self):
        _, value = self.preview('--on')
        self.assertEqual(self.apply(value)[0], 0)
        hook = self.groups()[1]['hooks'][0]
        (self.plugin / 'scripts' / setup.HOOK).unlink()
        import subprocess
        done = subprocess.run([hook['command'], *hook['args']], input=b'{}', capture_output=True, timeout=10,
                              env={'PATH': ''})
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b'', b''))

    def test_installed_gate_denies_only_bash_through_the_exec_launcher(self):
        import subprocess
        _, digest = self.preview('--on')
        self.assertEqual(self.apply(digest)[0], 0)
        handler = self.groups()[1]['hooks'][0]
        # The absolute Python used by the launcher must see only this synthetic account.
        # The machine-settings reader (settings.load) also asks for consent and the data root folder.
        (self.plugin / 'scripts/data_root.py').write_text(
            f'from pathlib import Path\nHOST = Path({str(self.host)!r})\n'
            'def consent_root():\n    return None\n'
            'def data_root():\n    return HOST.parent, "default"\n'
            'def read_data(name, limit=None):\n'
            '    assert name == "host.md"\n'
            '    return HOST.read_bytes()\n')
        for tool, command, expected in [('Bash', 'docker compose up', setup_hook_message()),
                                        ('Monitor', 'docker compose up', b''), ('Bash', 'ls', b'')]:
            with self.subTest(tool=tool, command=command):
                payload = json.dumps({'tool_name': tool, 'tool_input': {'command': command}}).encode()
                done = subprocess.run([handler['command'], *handler['args']], input=payload, capture_output=True,
                                      timeout=10, env={'PATH': '', 'FNL_METRICS': 'off'})
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, expected, b''))

    def test_each_named_config_folder_gets_the_group(self):
        second = self.home / 'work-claude'
        second.mkdir(mode=0o700)
        _, value = self.preview('--on', '--folder', str(self.claude), '--folder', str(second))
        self.assertEqual(self.apply(value)[0], 0)
        self.assertEqual(len(self.groups()), 2)
        other = json.loads((second / 'settings.json').read_text())['hooks']['PreToolUse']
        self.assertEqual(len(other), 1)
        self.assertEqual(other[0]['hooks'][0]['args'][-1], str(self.plugin / 'scripts' / setup.HOOK))
        for folders in ([str(self.claude)] * 2, [str(self.claude)] * 5):
            with self.subTest(count=len(folders)):
                argv = ['heavy_gate_setup.py', 'preview', '--on']
                for folder in folders:
                    argv += ['--folder', folder]
                with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(setup.main(), 1)

    def test_both_answers_previewed_then_either_applied(self):
        on_text, on = self.preview('--on')
        off_text, off = self.preview('--remove')
        self.assertNotEqual(on, off)
        self.assertIn('Answer: yes', on_text)
        self.assertIn('Answer: no', off_text)
        self.assertEqual(self.apply(off)[0], 0)
        self.assertIn('- Heavy-job gate: off\n', self.host.read_text())
        self.assertEqual(self.groups(), [self.other])
        # Applying one answer drops both stored plans.
        self.assertEqual(self.apply(on)[0], 1)
        self.assertEqual(list((self.root / 'state/heavy-gate-setup').glob('preview*.json')), [])

    def test_missing_section_and_settings_are_created(self):
        self.host.write_text('# Host\n')
        self.settings.unlink()
        _, value = self.preview('--on')
        self.assertEqual(self.apply(value)[0], 0)
        self.assertEqual(self.host.read_text(), '# Host\n\n## Heavy jobs\n\n- Heavy-job gate: on\n')
        self.assertEqual(len(self.groups()), 1)
        self.assertEqual(stat.S_IMODE(self.settings.stat().st_mode), 0o600)

    def test_refusals(self):
        _, value = self.preview('--on')
        self.assertEqual(self.apply(value, yes=False)[0], 1)
        self.assertEqual(self.apply('0' * 64)[0], 1)
        self.settings.write_text('{}')
        code, err = self.apply(value)
        self.assertEqual(code, 1)
        self.assertIn('preview again', err)
        self.assertEqual(self.settings.read_text(), '{}')

    def test_preview_refuses_a_literal_host_placeholder_in_the_install_path(self):
        for word in ('CLAUDE_PROJECT_DIR', 'CLAUDE_PLUGIN_ROOT', 'CLAUDE_PLUGIN_DATA'):
            install = self.home / ('${' + word + '}')
            with self.subTest(word=word), mock.patch.object(setup, '__file__',
                    str(install / 'skills/setup/scripts/heavy_gate_setup.py')):
                with self.assertRaisesRegex(setup.Refusal, 'host path placeholder'):
                    setup.hook_command()

    def test_git_work_tree_copy_is_refused(self):
        (self.plugin / '.git').mkdir()
        err = io.StringIO()
        with mock.patch.object(sys, 'argv', ['heavy_gate_setup.py', 'preview', '--on']), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(setup.main(), 1)
        self.assertIn('installed copy', err.getvalue())
        self.assertIn("plugins/cache", err.getvalue())
        self.assertIn("/setup delegation", err.getvalue())
        # Removal needs no script copy.
        self.preview('--remove')

    def test_duplicate_section_is_refused(self):
        self.host.write_text('## Heavy jobs\n\n## Heavy jobs\n')
        with mock.patch.object(sys, 'argv', ['heavy_gate_setup.py', 'preview', '--on']), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(setup.main(), 1)


if __name__ == '__main__':
    unittest.main()
