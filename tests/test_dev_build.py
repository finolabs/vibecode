"""Release flow against a synthetic account, checkout and command runner."""
import io
import json
import os
import stat
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests.settings_e2a_fixture import E2aRoot, document, settings
from tests.test_project_progress import ROOT, module


HEAD = 'a123456' + 'b' * 33
NEXT = 'b123456' + 'c' * 33
BRANCH = 'dev/v1.2.3'
ARGS = {'apply': ['make', 'install-dev'], 'return': ['make', 'install-stable'],
        'backup': ['make', 'backup'], 'current': ['make', 'current']}


class ReleaseFlowFixture(E2aRoot):
    def setUp(self):
        super().setUp()
        self.repo = self.home / 'sample'
        (self.repo / '.git').mkdir(parents=True)
        self.pp = module('release_progress_test', ROOT / 'scripts/project_progress.py')
        self.enterContext(mock.patch('os.getcwd', return_value=str(self.repo)))

    def run_main(self, main, *argv):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()


class ReleaseFlowSettingsTest(ReleaseFlowFixture):
    def test_missing_area_keeps_existing_output_and_is_quiet_in_doctor(self):
        self.install(document())
        doctor = module('release_doctor_test', ROOT / 'skills/setup/scripts/checkup.py')
        snap = settings.load(canonical_only=True)
        self.assertFalse(any('release_flow' in line for line in settings.show(snap)))
        self.assertNotIn('release_flow', str(doctor.settings_evidence(snap)))
        self.assertEqual(self.pp.release_lines(self.repo),
                         ['deferred-tests: on (default)', 'hosted-ci: off (default)'])
        hook = module('release_session_test', ROOT / 'scripts/session_start.py')
        self.assertNotIn('Release flow:', hook.state_block())

    def test_machine_setting_requires_conversion_and_two_booleans(self):
        setup = module('release_settings_test', ROOT / 'skills/setup/scripts/settings_setup.py')
        argv = ['set', 'release_flow', '--value', '{"release_branch":true,"dev_build":false}']
        self.host('## Release flow\nrelease_branch: on\ndev_build: on\n')
        self.assertEqual(settings.release_flow(), {})
        self.assertEqual(self.run_main(setup.main, *argv)[0], 1)
        self.assertFalse(self.path.exists())
        self.install(document())
        for value in ({'release_branch': True}, {'release_branch': True, 'dev_build': 0},
                      {'release_branch': True, 'dev_build': True, 'extra': False}):
            with self.subTest(value=value), self.assertRaises(settings.Refused):
                settings.check(json.dumps(document(release_flow=value)).encode())
        code, out, err = self.run_main(setup.main, *argv)
        self.assertEqual(code, 0, err)
        token = next(line.split()[-1] for line in out.splitlines() if line.startswith('Token: '))
        self.assertEqual(self.run_main(setup.main, *argv, '--yes', token)[0], 0)
        self.assertEqual(settings.release_flow(), {'release_branch': True, 'dev_build': False})

    def test_project_values_override_both_ways_and_clear_restores_user(self):
        self.install(document(release_flow={'release_branch': True, 'dev_build': False}))
        self.assertEqual(self.pp.release_flow(self.repo), {'release-branch': ('on', 'user'), 'dev-build': ('off', 'user')})
        for key, value in [('release-branch', 'off'), ('dev-build', 'on')]:
            self.assertEqual(self.run_main(self.pp.main, 'settings', '--set', f'{key}={value}')[0], 0)
        self.assertEqual(self.pp.release_lines(self.repo)[-2:], ['release-branch: off (project)', 'dev-build: on (project)'])
        self.assertEqual(self.run_main(self.pp.main, 'settings', '--clear', 'release-branch')[0], 0)
        self.assertEqual(self.pp.release_flow(self.repo)['release-branch'], ('on', 'user'))
        self.assertIn('dev-build', self.run_main(self.pp.main, 'settings', '--reset')[1])
        self.assertEqual(self.pp.release_flow(self.repo)['dev-build'], ('off', 'user'))

    def test_unapproved_and_unreadable_project_files_suppress_user_settings(self):
        self.install(document(release_flow={'release_branch': True, 'dev_build': True}))
        path = self.repo / '.finolabs/vibecode/settings.json'
        path.parent.mkdir(parents=True)
        path.write_text('{"version":1,"dev-build":"on"}')
        self.assertEqual(self.pp.release_flow(self.repo)['dev-build'], ('off', 'unapproved'))
        self.pp.set_setting(self.repo, 'dev-build', 'on')
        path.chmod(0o666)
        self.assertEqual(set(self.pp.release_flow(self.repo).values()), {('off', 'unreadable')})

    def test_start_line_uses_effective_fixed_words_and_is_absent_for_workers(self):
        self.install(document(release_flow={'release_branch': True, 'dev_build': False}))
        hook = module('release_session_test', ROOT / 'scripts/session_start.py')
        line = 'Release flow: release branch on'
        self.assertEqual(hook.state_block().splitlines().count(line), 1)
        with mock.patch.dict(os.environ, {'FNL_DISPATCH_ID': 'd20261204-020002-ad87', 'FNL_RUN_ROLE': 'worker'}):
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(hook.main(), 0)
            self.assertEqual(out.getvalue(), hook.WORKER_LINE)

    def test_merge_note_only_for_unexpected_heads_targeting_the_default_branch(self):
        gate = module('release_merge_test', ROOT / 'skills/review-gate/scripts/merge_check.py')
        self.install(document(release_flow={'release_branch': False, 'dev_build': False}))
        self.pp.set_setting(self.repo, 'release-branch', 'on')
        gh = self.enterContext(mock.patch.object(gate, 'gh', return_value='trunk\n'))
        origin = self.enterContext(mock.patch.object(gate, 'checkout_origin', return_value=('owner', 'sample')))
        for base, head, show in [('trunk', 'feature', True), ('trunk', BRANCH, False),
                                 ('trunk', 'hotfix/patch', False), ('dev/v1.2.3', 'feature', False)]:
            with self.subTest(base=base, head=head):
                line = gate.release_flow_note({'baseRefName': base, 'headRefName': head}, 'owner/sample')
                self.assertEqual(bool(line), show)
                if line:
                    self.assertTrue(line.startswith('note:'))
        origin.return_value = ('owner', 'other')
        gh.reset_mock()
        self.assertIsNone(gate.release_flow_note({'baseRefName': 'trunk', 'headRefName': 'feature'}, 'owner/sample'))
        gh.assert_not_called()


class DevBuildTest(ReleaseFlowFixture):
    def setUp(self):
        super().setUp()
        self.setup = module('dev_build_setup_test', ROOT / 'skills/setup/scripts/dev_build_setup.py')
        self.build = module('dev_build_test', ROOT / 'skills/verify/scripts/dev_build.py')
        self.config = self.repo / '.finolabs/vibecode/dev-build.json'
        self.code = self.build.pp.repository_code(self.repo)
        self.record = self.root / 'state/dev-build' / (self.code + '.json')
        self.install(document(release_flow={'release_branch': False, 'dev_build': True}))
        self.git = self.enterContext(mock.patch.object(self.build.checks, 'git', side_effect=self.git_result))
        self.launch_patch = mock.patch.object(self.build, 'run_command', return_value=(0, b''))
        self.launch = self.launch_patch.start()
        self.addCleanup(self.launch_patch.stop)
        self.branch, self.head, self.dirty, self.behind = BRANCH, HEAD, '', '0'

    def git_result(self, root, *args):
        self.assertEqual(root, self.repo)
        return 0, {'symbolic-ref': f'refs/heads/{self.branch}' if self.branch else '',
                   'rev-parse': self.head, 'status': self.dirty}[args[0]]

    def preview(self, commands=None, *extra):
        argv = [item for name, value in (ARGS if commands is None else commands).items()
                for item in ('--' + name, json.dumps(value))]
        code, out, err = self.run_main(self.setup.main, 'preview', *argv, *extra)
        self.assertEqual(code, 0, err)
        return next(line.split()[-1] for line in out.splitlines() if line.startswith('Digest: ')), out

    def approve(self, digest):
        code, _, err = self.run_main(self.setup.main, 'apply', '--yes', '--digest', digest)
        self.assertEqual(code, 0, err)

    def build_command(self, name):
        return self.run_main(self.build.main, name)

    def test_preview_approval_and_remove_never_run_commands(self):
        digest, shown = self.preview({key: ARGS[key] for key in ('apply', 'return')}, '--migrates-data')
        self.assertIn('backup', shown.lower())
        self.assertFalse(self.config.exists())
        self.assertNotEqual(self.run_main(self.setup.main, 'apply', '--digest', digest)[0], 0)
        self.assertNotEqual(self.run_main(self.setup.main, 'apply', '--yes', '--digest', '0' * 64)[0], 0)
        self.approve(digest[:12])
        self.assertIn('make', self.build_command('show')[1])
        original = self.config.read_bytes()
        code, out, err = self.run_main(self.setup.main, 'remove')
        self.assertEqual(code, 0, err)
        self.assertTrue(self.config.exists())
        digest = next(line.split()[-1] for line in out.splitlines() if line.startswith('Digest: '))
        self.approve(digest)
        self.assertFalse(self.config.exists())
        backup, = self.config.parent.glob('dev-build.json.bak-*')
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        self.launch.assert_not_called()

    def test_refused_apply_runs_no_command(self):
        self.assertNotEqual(self.build_command('apply')[0], 0)
        self.approve(self.preview()[0])
        self.build.pp.set_setting(self.repo, 'dev-build', 'off')
        self.assertNotEqual(self.build_command('apply')[0], 0)
        self.build.pp.set_setting(self.repo, 'dev-build', 'on')
        for branch in ('main', 'dev/v1.2', 'dev/v1.2.3-rc.1', ''):
            with self.subTest(branch=branch):
                self.branch = branch
                self.assertNotEqual(self.build_command('apply')[0], 0)
        self.branch = BRANCH
        self.dirty = '?? untracked\n'
        self.assertNotEqual(self.build_command('apply')[0], 0)
        self.dirty = ''
        with mock.patch.dict(os.environ, {'FNL_DISPATCH_ID': 'd20261204-020002-ad87', 'FNL_RUN_ROLE': 'worker'}):
            self.assertNotEqual(self.build_command('apply')[0], 0)
            self.assertNotEqual(self.build_command('return')[0], 0)
        self.launch.assert_not_called()
        self.assertFalse(self.record.exists())

    def test_changed_file_runs_nothing_until_approved_again(self):
        self.approve(self.preview()[0])
        self.config.write_bytes(self.config.read_bytes() + b'\n')
        self.assertNotEqual(self.build_command('apply')[0], 0)
        self.assertNotEqual(self.build_command('return')[0], 0)
        self.launch.assert_not_called()
        self.approve(self.preview()[0])
        self.assertEqual(self.build_command('apply')[0], 0)

    def test_setup_rejects_shells_inline_code_and_oversized_argv(self):
        for argv in ('make install', ['bash', '-c', 'install'], ['python3', '-c', 'install'], ['env', 'make'],
                     ['make', 'a' * 1024], ['make', 'new\nline']):
            with self.subTest(argv=argv):
                self.assertNotEqual(self.run_main(self.setup.main, 'preview', '--apply', json.dumps(argv),
                                                  '--return', json.dumps(ARGS['return']))[0], 0)
        self.assertFalse(self.config.exists())
        self.launch.assert_not_called()

    def test_unsafe_and_oversized_command_files_run_nothing(self):
        self.approve(self.preview()[0])
        original = self.config.read_bytes()
        self.config.chmod(0o666)
        self.assertNotEqual(self.build_command('apply')[0], 0)
        self.config.chmod(0o600)
        self.config.write_bytes(b' ' * 65537)
        self.assertNotEqual(self.build_command('apply')[0], 0)
        self.config.unlink()
        target = self.config.with_name('other.json')
        target.write_bytes(original)
        self.config.symlink_to(target)
        self.assertNotEqual(self.build_command('apply')[0], 0)
        self.assertNotEqual(self.build_command('return')[0], 0)
        self.launch.assert_not_called()

    def test_failed_backup_stops_and_failed_apply_keeps_previous_good_commit(self):
        self.approve(self.preview()[0])
        self.launch.return_value = (1, b'')
        self.assertNotEqual(self.build_command('apply')[0], 0)
        self.launch.assert_called_once_with('backup', ARGS['backup'], self.repo)
        self.launch.side_effect = [(0, b''), (0, b''), (1, HEAD[:7].encode())]
        self.assertIn(': confirmed.', self.build_command('apply')[1])
        self.head = NEXT
        self.launch.side_effect = [(0, b''), (1, b'')]
        code, out, err = self.build_command('apply')
        self.assertNotEqual(code, 0)
        self.assertIn('dev_build.py return', out + err)
        record = json.loads(self.record.read_bytes())
        self.assertEqual(set(record), {'commit', 'branch', 'time', 'outcome', 'previous_good_commit'})
        self.assertEqual((record['outcome'], record['commit'], record['previous_good_commit']), ('failed', HEAD, HEAD))
        self.assertEqual(stat.S_IMODE(self.record.stat().st_mode), 0o600)

    def test_unconfirmed_is_a_success_and_return_works_off_on_any_branch(self):
        self.approve(self.preview()[0])
        self.launch.side_effect = [(0, b''), (0, b''), (1, b'unknown'), (0, b'')]
        code, out, err = self.build_command('apply')
        self.assertEqual(code, 0, err)
        self.assertIn('unconfirmed', out)
        self.branch = 'main'
        self.build.pp.set_setting(self.repo, 'dev-build', 'off')
        self.assertEqual(self.build_command('return'), (0, 'Return command succeeded. Stable version unverified.\n', ''))
        self.launch.assert_called_with('return', ARGS['return'], self.repo)
        self.assertEqual(self.build_command('status')[1], 'none\n')

    def test_launch_keeps_argv_and_uses_checks_environment_and_time_limit(self):
        self.launch_patch.stop()
        argv = ['make', 'argument;literal']
        with mock.patch.object(self.build.checks.run_env, 'environment', return_value={'PATH': os.defpath}), \
                mock.patch.object(self.build.subprocess, 'run') as run:
            run.return_value = self.build.subprocess.CompletedProcess([], 0, b'current')
            self.assertEqual(self.build.run_command('current', argv, self.repo), (0, b'current'))
            command = run.call_args.args[0]
            self.assertEqual(Path(command[2]).name, 'heavy_run.py')
            self.assertEqual(command[command.index('--max-minutes') + 1], '15')
            self.assertEqual(command[command.index('--') + 1:], argv)
            self.assertEqual(run.call_args.kwargs['env'], {'PATH': os.defpath})
            self.assertEqual(run.call_args.kwargs['cwd'], self.repo)
            self.assertFalse(run.call_args.kwargs.get('shell', False))
            run.return_value = self.build.subprocess.CompletedProcess([], 0, b'')
            self.assertEqual(self.build.run_command('apply', argv, self.repo), (0, b''))
            command = run.call_args.args[0]
            self.assertEqual(command[command.index('--max-minutes') + 1], '30')

    def test_status_counts_moves_of_the_recorded_branch_and_report_uses_it(self):
        self.approve(self.preview()[0])
        self.assertEqual(self.build_command('apply')[0], 0)
        self.branch = 'main'
        status = module('release_status_test', ROOT / 'skills/status/scripts/status_report.py')
        with mock.patch.object(self.build.state, 'git', return_value=(0, '0\n')) as git:
            self.assertIn('0 behind', self.build_command('status')[1])
            git.assert_called_with(self.repo, 'rev-list', '--count', f'{HEAD}..refs/heads/{BRANCH}')
            git.return_value = 0, '3\n'
            line = self.build_command('status')[1].strip()
            self.assertIn(f'{HEAD[:7]}', line)
            self.assertIn(BRANCH, line)
            self.assertIn('3 behind', line)
            self.assertIn(line, status.table(status.report(self.repo)))
