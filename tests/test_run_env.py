"""Environment-boundary tests use synthetic mappings and compare names only."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import run_env
import delegate_env


class RunEnvironmentTest(unittest.TestCase):
    def test_session_cookie_substrings_require_individual_approval(self):
        for name in ('J' + 'SESSIONID', 'PHP' + 'SESSID', 'WEB_' + 'SESSID', 'X' + 'SESSID' + 'Y'):
            with self.subTest(case=name):
                self.assertTrue(run_env.SENSITIVE.search(name), 'sensitive name missed')
                text = '## Delegate environment\n- codex: ' + name
                with self.assertRaises(ValueError):
                    delegate_env.names_from_host(text + '\n', 'codex')
                self.assertEqual(delegate_env.names_from_host(text + '; approved: yes\n', 'codex'), [name])
        name = 'AUTHOR' + '_NAME'
        self.assertFalse(run_env.SENSITIVE.search(name))
        self.assertEqual(delegate_env.names_from_host('## Delegate environment\n- codex: ' + name + '\n', 'codex'), [name])

    def setUp(self):
        # Production refuses writable ancestors. Simulate a trusted temporary
        # parent so all fixtures remain in scratch space, never a real home.
        parent = Path(tempfile.gettempdir()).resolve().stat()
        original = os.fstat
        def trusted_scratch(fd):
            info = original(fd)
            if (info.st_dev, info.st_ino) == (parent.st_dev, parent.st_ino):
                fields = list(info)
                fields[0] &= ~0o022
                return os.stat_result(fields)
            return info
        patch = mock.patch.object(run_env.os, 'fstat', side_effect=trusted_scratch)
        patch.start()
        self.addCleanup(patch.stop)

    def test_only_allowlisted_names_and_explicit_form_names(self):
        source = {k: 'synthetic' for k in (*run_env.BASE_NAMES, 'EXTRA', 'ACCOUNT_TOKEN', 'CLAUDE_CONFIG_DIR')}
        env = run_env.environment(source)
        self.assertEqual(set(env), set(run_env.BASE_NAMES))
        with tempfile.TemporaryDirectory() as folder:
            env = run_env.environment(source, ['EXTRA'], {'CLAUDE_CONFIG_DIR': str(Path(folder).resolve())})
            self.assertEqual(set(env), {*run_env.BASE_NAMES, 'EXTRA', 'CLAUDE_CONFIG_DIR'})
        self.assertEqual(set(run_env.environment({})), set())
        with self.assertRaises(ValueError):
            run_env.environment(source, explicit={'OTHER': 'value'})

    def test_host_names_default_none_and_approval_is_individual(self):
        for text in ('', '## Other\nanything\n', '## Delegate environment\n- codex: none\n'):
            self.assertEqual(delegate_env.names_from_host(text, 'codex'), [])
        text = ('## Delegate environment\n- codex: BUILD_MODE\n'
                '- claude: ACCOUNT_TOKEN; approved: yes\n## Other\nignored\n')
        self.assertEqual(delegate_env.names_from_host(text, 'codex'), ['BUILD_MODE'])
        self.assertEqual(delegate_env.names_from_host(text, 'claude'), ['ACCOUNT_TOKEN'])
        with self.assertRaises(ValueError):
            delegate_env.names_from_host(text.replace('; approved: yes', ''), 'codex')

    def test_sensitive_names_use_underscore_parts_for_additions(self):
        for name in ('AUTHOR_NAME', 'PASSENGER', 'COMPASS', 'SESSIONS_DIR'):
            self.assertFalse(run_env.SENSITIVE.search(name), 'unrelated name flagged')
            self.assertEqual(delegate_env.names_from_host('## Delegate environment\n- codex: ' + name + '\n',
                                                          'codex'), [name])
        for name in ('AUTH_TOKEN', 'DB_PASS'):
            self.assertTrue(run_env.SENSITIVE.search(name), 'sensitive name missed')
            with self.assertRaises(ValueError):
                delegate_env.names_from_host('## Delegate environment\n- codex: ' + name + '\n', 'codex')

    def test_names_controls_duplicates_and_malformed_section_refuse(self):
        bad = ['lower', 'A-B', 'A*', 'A=value', 'A' * 65, 'LD_PRELOAD', 'DYLD_INSERT_LIBRARIES',
               'BASH_ENV', 'ENV', 'NODE_OPTIONS', 'PYTHONPATH', 'PERL5OPT', 'RUBYOPT',
               'GIT_CONFIG_COUNT', 'HTTPS_PROXY', 'SSL_CERT_FILE', 'A\n- codex: A',
               'none\n- codex: BUILD_MODE', 'PATH', 'HOME', 'CLAUDE_CONFIG_DIR', 'ACCOUNT_PASSWORD']
        for name in bad:
            with self.subTest(case=bad.index(name)), self.assertRaises(ValueError):
                delegate_env.names_from_host('## Delegate environment\n- codex: ' + name + '\n', 'codex')
        for text in ('## Delegate environment\ncomment\n',
                     '## Delegate environment\n## Delegate environment\n',
                     '## Delegate environment\n## Delegate environment',
                     '## Delegate environment\n- unknown: BUILD_MODE\n',
                     '## Delegate environment\n- claude: CODEX_HOME\n',
                     '## Delegate environment\n- codex: USER\n- codex: USER\n',
                     '## Delegate environment\n- codex: BUILD_MODE; approved: no\n'):
            with self.assertRaises(ValueError):
                delegate_env.names_from_host(text, 'codex')

    def test_child_sees_only_allowlisted_names_from_synthetic_source(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        account(self, Path(tmp.name))  # never this machine's own converted settings
        source = {'PATH': os.defpath, 'HOME': '/' + 'synthetic', 'LANG': 'C',
                  'TMPDIR': tempfile.gettempdir(), 'USER': 'synthetic', 'LOGNAME': 'synthetic',
                  'FNL_DISPATCH_ID': 'synthetic', 'FNL_RUN_ROLE': 'synthetic',
                  'EXTRA': 'synthetic', 'BUILD_MODE': 'synthetic', 'ACCOUNT_TOKEN': 'synthetic'}
        host = '## Delegate environment\n- codex: BUILD_MODE\n- codex: USER\n- codex: LOGNAME\n'
        self.assertEqual(delegate_env.names_from_host(host, 'codex'), ['BUILD_MODE', 'USER', 'LOGNAME'])
        env = delegate_env.environment('codex', source, host)
        self.assertEqual(set(env), {*run_env.BASE_NAMES, 'BUILD_MODE'})
        self.assertIn('USER', env)
        self.assertIn('LOGNAME', env)
        # Python may add locale/runtime names; no values are emitted or compared.
        code = ('import os,sys; allowed={"PATH","HOME","LANG","TMPDIR","USER","LOGNAME","FNL_DISPATCH_ID",'
                '"FNL_RUN_ROLE","BUILD_MODE","LC_CTYPE","__CF_USER_TEXT_ENCODING"}; '
                'sys.exit(0 if set(os.environ) <= allowed and "BUILD_MODE" in os.environ '
                'and "USER" in os.environ and "LOGNAME" in os.environ else 1)')
        child = subprocess.run([sys.executable, '-I', '-c', code], env=env, capture_output=True)
        self.assertEqual(child.returncode, 0)
        self.assertEqual(child.stdout, b'')
        with mock.patch.object(delegate_env, 'validate_dispatch'), \
                mock.patch.object(delegate_env, 'prepare_logs'), \
                mock.patch.object(delegate_env.subprocess, 'call', return_value=0) as call, \
                mock.patch.object(delegate_env.dr, 'read_data', return_value=host.encode()), \
                mock.patch.dict(os.environ, source, clear=True), \
                mock.patch.object(sys, 'argv', ['delegate_env.py', '--family', 'codex', '--', 'synthetic-command']):
            self.assertEqual(delegate_env.main(), 0)
            self.assertEqual(set(call.call_args.kwargs['env']), {*run_env.BASE_NAMES, 'BUILD_MODE'})

    def test_dispatch_cli_reads_canonical_host_and_starts_a_real_child(self):
        import log_scan
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            home = account(self, root / 'home')
            config = home / '.finolabs/vibecode/host.md'
            config.parent.mkdir(parents=True)
            config.write_text('## Delegate environment\n- codex: BUILD_MODE\n')
            logs = root / 'logs'
            source = {name: 'synthetic' for name in ('FNL_DISPATCH_ID', 'EXTRA', 'BUILD_MODE', 'ACCOUNT_TOKEN')}
            source.update(PATH=os.defpath, HOME=str(home), LANG='C', TMPDIR=str(root))
            code = ('import os,sys; expected={"PATH","HOME","LANG","TMPDIR","FNL_DISPATCH_ID",'
                    '"FNL_RUN_ROLE","BUILD_MODE","LC_CTYPE","__CF_USER_TEXT_ENCODING"}; '
                    'sys.exit(0 if set(os.environ) <= expected and "BUILD_MODE" in os.environ else 1)')
            argv = ['delegate_env.py', '--family', 'codex', '--', sys.executable, '-I', '-c', code]
            with mock.patch.object(delegate_env, 'validate_dispatch'), \
                    mock.patch.dict(os.environ, source, clear=True), mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(log_scan, 'run_log_folder', return_value=logs):
                self.assertEqual(delegate_env.main(), 0)
            self.assertEqual(logs.stat().st_mode & 0o777, 0o700)
            logs.chmod(0o755)
            output = io.StringIO()
            with mock.patch.object(delegate_env, 'validate_dispatch'), \
                    mock.patch.dict(os.environ, source, clear=True), mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(log_scan, 'run_log_folder', return_value=logs), \
                    mock.patch.object(delegate_env.subprocess, 'call') as call, contextlib.redirect_stderr(output):
                self.assertEqual(delegate_env.main(), 125)
            self.assertEqual(output.getvalue(), 'delegate_env: refused: log_scan: run-log folder is open to other users; run chmod 700 on it and retry\n')
            call.assert_not_called()

    def test_additional_denied_names_and_individual_secret_approval(self):
        for name in ('NODE_EXTRA_CA_CERTS', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE',
                     'NODE_TLS_REJECT_UNAUTHORIZED', 'NODE_PATH', 'PERLLIB', 'SHELLOPTS',
                     'PS4', 'PROMPT_COMMAND', 'JAVA_TOOL_OPTIONS'):
            with self.assertRaises(ValueError):
                run_env.environment({name: 'synthetic'}, [name])
        for word in ('PASS', 'AUTH', 'COOKIE', 'SESSION', 'PRIVATE', 'PASSWD', 'PASSPHRASE', 'SESSIONID', 'COOKIES'):
            name = 'BUILD_' + word
            text = '## Delegate environment\n- codex: ' + name
            with self.assertRaises(ValueError):
                delegate_env.names_from_host(text, 'codex')
            self.assertEqual(delegate_env.names_from_host(text + '; approved: yes', 'codex'), [name])

    def test_claude_config_directory_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            config = root / 'config'
            config.mkdir(mode=0o700)
            def build(path, family='claude'):
                return delegate_env.environment(family, {}, '', str(path))
            self.assertEqual(set(build(config)), {'CLAUDE_CONFIG_DIR', 'FNL_AFK_STOP', 'FNL_AFK_PERMIT', 'FNL_PROOF_NUDGE'})
            for path in ('', 'relative' + '/config', str(config / '..' / 'config')):
                with self.assertRaises(ValueError):
                    build(path)
            with self.assertRaises(ValueError):
                build(config, 'codex')
            link = root / 'link'
            link.symlink_to(config, target_is_directory=True)
            with self.assertRaises((OSError, ValueError)):
                build(link)
            for mode in (0o720, 0o702):
                config.chmod(mode)
                with self.assertRaises(ValueError):
                    build(config)
            config.chmod(0o700)
            with mock.patch.object(run_env.os, 'getuid', return_value=os.getuid() + 1), self.assertRaises(ValueError):
                build(config)
            for ancestor in (root, config):
                marker = ancestor / '.git'
                marker.write_text('synthetic worktree marker')
                with self.assertRaises(ValueError):
                    build(config)
                marker.unlink()
            config.rmdir()
            config.write_text('not a directory')
            with self.assertRaises((OSError, ValueError)):
                build(config)

    def test_child_exit_is_distinct_from_wrapper_refusal(self):
        # Keep host sandbox and load-guard settings out of this mocked launch.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        account(self, Path(tmp.name))  # never this machine's own converted settings
        for child, expected in ((0, 0), (2, 2), (125, 1), (-9, 1)):
            output = io.StringIO()
            with mock.patch.object(delegate_env, 'validate_dispatch'), \
                    mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch.object(delegate_env.dr, 'read_data', side_effect=FileNotFoundError), \
                    mock.patch.object(delegate_env, 'environment', return_value={}), \
                    mock.patch.object(delegate_env, 'prepare_logs'), \
                    mock.patch.object(delegate_env.subprocess, 'call', return_value=child), \
                    mock.patch.object(sys, 'argv', ['delegate_env.py', '--family', 'codex', '--', 'synthetic']), \
                    contextlib.redirect_stderr(output):
                self.assertEqual(delegate_env.main(), expected)
            self.assertEqual(output.getvalue(), '')
        output = io.StringIO()
        with mock.patch.object(sys, 'argv', ['delegate_env.py', '--unknown']), \
                contextlib.redirect_stderr(output), self.assertRaises(SystemExit) as stopped:
            delegate_env.main()
        self.assertEqual(stopped.exception.code, 125)
        self.assertEqual(output.getvalue(), 'delegate_env: refused\n')

    def test_documentation_comments_cannot_grant_environment_names(self):
        text = ('## Delegate environment\n<!-- Documentation only.\n'
                '- codex: ACCOUNT_TOKEN; approved: yes\n-->\n- codex: none\n')
        self.assertEqual(delegate_env.names_from_host(text, 'codex'), [])
        with self.assertRaises(ValueError):
            delegate_env.names_from_host(text.replace('-->', ''), 'codex')

    def test_template_strictly_parses_for_each_family(self):
        text = (ROOT / 'skills/delegate/references/host-template.md').read_text()
        for family in delegate_env.FAMILIES:
            self.assertEqual(delegate_env.names_from_host(text, family), [])
        self.assertIn("--disallowedTools 'mcp__demo-notes__*'", text)
        self.assertIn("-c 'mcp_servers.demo-notes.enabled=false'", text)


if __name__ == '__main__':
    unittest.main()


class HookSwitchTest(unittest.TestCase):
    def test_a_hook_switch_may_only_be_turned_off(self):
        self.assertEqual(run_env.environment({}, (), {'FNL_AFK_STOP': 'off'}), {'FNL_AFK_STOP': 'off'})
        for value in ('on', '', '1'):
            with self.assertRaises(ValueError):
                run_env.environment({}, (), {'FNL_AFK_PERMIT': value})


class MetricsSwitchTest(unittest.TestCase):
    """Launchers keep the off switch (docs/specs/dashboard-metrics.md): FNL_METRICS=off reaches the child, the
    FNL_STATE_DIR override path never does."""

    BASE = {'PATH': '/usr/bin:/bin', 'HOME': '/synthetic', 'LANG': 'C', 'OTHER': 'x'}

    def test_the_off_switch_is_derived_for_the_child(self):
        for extra in ({'FNL_METRICS': 'off'}, {'FNL_METRICS': 'OFF'}, {'FNL_METRICS': 'Off'},
                      {'FNL_STATE_DIR': '/synthetic/state'}, {'FNL_STATE_DIR': ''},
                      {'FNL_METRICS': 'on', 'FNL_STATE_DIR': ''}):
            with self.subTest(extra=extra):
                env = run_env.environment({**self.BASE, **extra})
                self.assertEqual(env, {**run_env.environment(self.BASE), 'FNL_METRICS': 'off'})
                self.assertNotIn('FNL_STATE_DIR', env)
        for extra in ({}, {'FNL_METRICS': 'on'}, {'FNL_METRICS': ''}):
            with self.subTest(extra=extra):
                env = run_env.environment({**self.BASE, **extra})
                self.assertEqual(env, {'PATH': '/usr/bin:/bin', 'HOME': '/synthetic', 'LANG': 'C'})

    def test_an_explicitly_named_metrics_value_is_never_copied(self):
        for value in ('on', '', 'anything'):
            with self.subTest(value=value):
                env = run_env.environment({**self.BASE, 'FNL_METRICS': value}, ['FNL_METRICS', 'OTHER'])
                self.assertEqual(env, {'PATH': '/usr/bin:/bin', 'HOME': '/synthetic', 'LANG': 'C', 'OTHER': 'x'})
        env = run_env.environment({**self.BASE, 'FNL_METRICS': 'OFF'}, ['FNL_METRICS'])
        self.assertEqual(env['FNL_METRICS'], 'off')

    def test_the_override_name_is_refused(self):
        with self.assertRaises(ValueError):
            run_env.validate_name('FNL_STATE_DIR')
        with self.assertRaises(ValueError):
            run_env.environment({'FNL_STATE_DIR': '/synthetic'}, ['FNL_STATE_DIR'])

    def test_heavy_run_refuses_to_pass_the_override_before_any_child_starts(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / 'ran'
            done = subprocess.run(
                [sys.executable, '-I', str(ROOT / 'skills/verify/scripts/heavy_run.py'), 'run', '--pass-env',
                 'FNL_STATE_DIR', '--', sys.executable, '-c', 'open(%r, "w").close()' % str(marker)],
                env={'PATH': os.environ.get('PATH', ''), 'FNL_STATE_DIR': folder}, capture_output=True, text=True,
                timeout=30)
            self.assertEqual(done.returncode, 2)
            self.assertIn('refused environment name', done.stderr)
            self.assertFalse(marker.exists())

    def test_the_private_rule_agrees_with_the_metrics_rule(self):
        import fnl_metrics
        metrics_values = (None, 'off', 'OFF', 'Off', 'on', '')
        state_values = (None, '', '/synthetic/state')
        for metrics in metrics_values:
            for state in state_values:
                env = {key: value for key, value in (('FNL_METRICS', metrics), ('FNL_STATE_DIR', state))
                       if value is not None}
                with self.subTest(env=env):
                    self.assertEqual(run_env._metrics_off(env), fnl_metrics.command_writes_off(env))

    def test_the_five_copies_stay_equal(self):
        original = (ROOT / 'scripts/run_env.py').read_bytes()
        for skill in ('verify', 'delegate', 'setup', 'update'):
            with self.subTest(skill=skill):
                self.assertEqual((ROOT / 'skills' / skill / 'scripts/run_env.py').read_bytes(), original)
