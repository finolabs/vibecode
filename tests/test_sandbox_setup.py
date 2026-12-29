"""The shared sandbox setup (docs/specs/shared-sandbox.md part I and part J test 8), with a fake `srt` and fake agents."""
import contextlib
import fcntl
import io
import os
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

from tests.test_shared_sandbox import FAKE_SRT, SandboxFixture, VERSION

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/setup/scripts'))
import checkup
import sandbox_policy as sp
import sandbox_setup


class SandboxSetupTest(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.host = self.root / 'host.md'
        # Which agents have a recorded run changes over time; these tests check both words.
        runs = mock.patch.dict(sp.RECORDED_RUNS, clear=True)
        runs.start()
        self.addCleanup(runs.stop)
        (self.bin / 'srt').symlink_to(self.srt)  # as npm installs it

    def run_setup(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.source, clear=True), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = sandbox_setup.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def preview(self, *args):
        code, out, err = self.run_setup('preview', *args)
        self.assertEqual((code, err), (0, ''))
        self.assert_clean()
        return out, re.search(r'^Digest: ([0-9a-f]{64})$', out, re.M)[1]

    def turn_on(self, *args):
        out, digest = self.preview('--on', *args)
        self.assertEqual(self.run_setup('apply', '--digest', digest, '--yes'), (0, 'Shared sandbox on.\n', ''))
        return out

    def assert_refused(self, *args, says):
        before = self.host.read_bytes() if self.host.exists() else None
        code, out, err = self.run_setup(*args)
        self.assertEqual((code, out), (1, ''))
        self.assertIn(says, err)
        self.assertEqual(self.host.read_bytes() if self.host.exists() else None, before)
        self.assert_clean()
        return err

    # Preview, apply, remove

    def test_converted_removal_preview_omits_other_machine_settings(self):
        machine = self.root / 'settings.json'
        machine.write_text('{"schema":1,"converted":"2026-11-01","reach":{"codex":{"claude":"private-content"}}}')
        machine.chmod(0o600)
        old = machine.read_bytes()
        shown, _ = self.preview('--remove')
        self.assertNotIn('private-content', shown)
        self.assertNotIn('"reach"', shown)
        self.assertEqual(machine.read_bytes(), old)

    def test_a_preview_shows_the_section_and_the_policy_and_writes_neither(self):
        desktop, hidden = self.agybird / 'desktop.mjs', self.base / 'private'
        out, _ = self.preview('--on', '--network', 'pypi.org', '--extra-writable', str(self.base / 'build'),
                              '--extra-read-denied', str(hidden), '--desktop-script', str(desktop))
        self.assertFalse(self.host.exists())
        for text in (f'srt: {self.srt}\nsrt version: {VERSION}\n', f'  {self.bin}/node\n  {desktop}\n',
                     'Codex: dry run passed; real run: unverified', f'+- srt: {self.srt}, version {VERSION}\n',
                     '+- Network: api.github.com, pypi.org\n', f'+- Extra writable: {self.base}/build\n',
                     f'+- Extra read-denied: {hidden}\n', f'+- Antigravity desktop: {self.bin}/node, {desktop}\n'):
            self.assertIn(text, out)
        # The policy a run in this checkout would get: shared entries once, a family's own with its name.
        for text in (f'  {self.worktree}\n', f'  {self.base}/fnl-run-<random>\n', f'  {self.main}/.git/hooks\n',
                     f'  {self.home}/.codex/sessions (Codex)\n', f'  {self.home}/.ssh\n', '  github.com\n',
                     '  api.openai.com (Codex)\n', '  pypi.org\n'):
            self.assertEqual(out.count(text), 1, text)
        self.assertNotIn('May read all the same', out)
        self.assertEqual(self.rows('agent'), [])
        self.assertEqual({tuple(row['args'][3:]) for row in self.rows('srt')}, {(*sp.MARK, '/usr/bin/true')})

    def test_a_preview_moves_github_to_the_allowed_hosts_when_runs_may_push(self):
        denied, _ = self.preview('--on')
        allowed, _ = self.preview('--on', '--push')
        self.assertGreater(denied.index('  github.com\n'), denied.index('May never connect to'))
        self.assertLess(allowed.index('  github.com\n'), allowed.index('May never connect to'))
        self.assertIn('+- Network: api.github.com, github.com\n', allowed)

    def test_a_preview_shows_what_stays_readable_inside_a_hidden_folder(self):
        out, _ = self.preview('--on', '--extra-read-denied', str(self.base))
        shown = out.split('May read all the same, inside those:\n')[1].split('May connect')[0]
        self.assertIn(f'  {self.worktree}\n', shown)

    def test_only_the_confirmed_preview_is_written_and_a_run_then_starts_inside_it(self):
        before = (b'# Host\r\n\r\n```md\r\n## Sandbox\r\n- Shared sandbox: on\r\n```\r\n\r\n## Other\r\n- x\r\n')
        self.host.write_bytes(before)
        _, digest = self.preview('--on')
        self.assert_refused('apply', '--digest', digest, says='clear yes')
        self.assert_refused('apply', '--digest', '0' * 64, '--yes', says='digest mismatch')
        self.assert_refused('apply', '--digest', digest[:12], '--yes', says='full 64-hex')
        self.turn_on()
        written = self.host.read_bytes()
        self.assertTrue(written.startswith(before))
        self.assertNotIn(b'\n', written.replace(b'\r\n', b''))
        [backup] = self.root.glob('host.md.bak-*')
        self.assertEqual((backup.read_bytes(), backup.stat().st_mode & 0o777), (before, 0o600))
        self.assertEqual(sp.reading(written.decode())['srt'], self.srt)
        # A plan is applied once.
        self.assertEqual(self.run_setup('apply', '--digest', digest, '--yes')[0], 1)
        self.policy()
        self.assertEqual(self.rows('agent')[-1]['argv'], self.codex())
        # Remove takes out the section and nothing else.
        out, digest = self.preview('--remove')
        self.assertIn('-- Shared sandbox: on', out)
        self.assertEqual(self.run_setup('apply', '--digest', digest, '--yes')[0], 0)
        self.assertEqual(self.host.read_bytes().rstrip(), before.rstrip())
        self.assertTrue(self.srt.exists())

    def test_a_new_preview_replaces_the_section_in_place(self):
        self.config('- Extra writable: /synthetic\n\n## After\n\n- y\n', before='## Before\n- x\n\n')
        self.turn_on('--network', 'pypi.org')
        text = self.host.read_text()
        self.assertTrue(text.startswith('## Before\n- x\n\n## Sandbox\n\n- Shared sandbox: on ('))
        self.assertTrue(text.endswith('- Network: api.github.com, pypi.org\n\n## After\n\n- y\n'), text)
        self.assertNotIn('/synthetic', text)

    def test_a_preview_expires_and_a_changed_host_or_srt_needs_a_new_one(self):
        _, digest = self.preview('--on')
        with mock.patch.object(sandbox_setup.time, 'time', return_value=sandbox_setup.time.time() + 3601):
            self.assert_refused('apply', '--digest', digest, '--yes', says='expired')
        self.host.write_text('## Other\n')
        self.assert_refused('apply', '--digest', digest, '--yes', says='host.md changed')
        self.host.unlink()
        (self.base / 'version').write_text('0.0.84')
        self.assert_refused('apply', '--digest', digest, '--yes', says='srt changed its version')
        (self.base / 'version').write_text(VERSION)
        self.srt.chmod(0o775)
        self.assert_refused('apply', '--digest', digest, '--yes', says='only its owner can write')

    def test_a_preview_never_replaces_one_that_is_being_applied(self):
        self.preview('--on')
        plan = self.root / 'state/sandbox-setup/preview.json'
        before, folder = plan.read_bytes(), os.open(plan.parent, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        fcntl.flock(folder, fcntl.LOCK_EX)
        self.assertEqual(self.run_setup('preview', '--on', '--network', 'pypi.org')[0], 1)
        self.assertEqual(plan.read_bytes(), before)

    def test_two_sections_are_never_edited(self):
        self.config(before='## Sandbox\n\n')
        self.assert_refused('preview', '--remove', says='two Sandbox sections')

    # 8. The srt path

    def test_an_unsafe_srt_is_refused_and_never_run(self):
        link = self.base / 'tools/link'
        link.symlink_to(self.srt)
        error = self.assert_refused('preview', '--on', '--srt', str(link), says='a link')
        self.assertIn(f'pass its target, {self.srt}', error)
        for mode in (0o775, 0o757):
            with self.subTest(mode=oct(mode)):
                self.srt.chmod(mode)
                self.assert_refused('preview', '--on', '--srt', str(self.srt), says='only its owner can write')
        self.srt.chmod(0o755)
        for folder in (self.base / 'tools', self.srt):
            self.assert_refused('preview', '--on', '--extra-writable', str(folder), says='inside a folder a run can write')
        (self.base / 'tools/.git').mkdir()
        error = self.assert_refused('preview', '--on', says='inside a git work tree')
        # The advice works for an nvm clone: its own folder, an exact version and the file to name.
        self.assertIn('npm install --prefix "$HOME/.local/opt/sandbox-runtime-0.0.83" --save-exact '
                      '@anthropic-ai/sandbox-runtime@0.0.83\n', error)
        self.assertIn('/node_modules/@anthropic-ai/sandbox-runtime/dist/cli.js', error)
        (self.base / 'tools/.git').rmdir()
        self.assert_refused('preview', '--on', '--srt', 'tools/srt', says='refused folder')
        self.assert_refused('preview', '--on', '--srt', str(self.base / 'none'), says='no such file')
        (self.bin / 'srt').unlink()
        self.assert_refused('preview', '--on', says='not found on PATH')
        self.assertEqual(self.rows('srt'), [])

    def test_an_interpreter_from_a_git_clone_is_refused_by_name(self):
        clone = self.base / 'nvm/bin'
        clone.mkdir(parents=True)
        (self.base / 'nvm/.git').mkdir()
        self.script(clone / 'node', '#!{python}\n')
        self.script(self.srt, FAKE_SRT.replace('#!{python}', '#!/usr/bin/env node'))
        self.source['PATH'] = f'{clone}:{self.source["PATH"]}'
        self.assertIn("not nvm's", self.assert_refused('preview', '--on', says='node is inside a git work tree'))
        self.script(self.srt, '#!\n')
        self.assert_refused('preview', '--on', says='unknown interpreter')

    def test_a_srt_that_refuses_the_policy_or_reports_no_version_is_refused(self):
        (self.base / 'refuse').write_text('')
        self.assert_refused('preview', '--on', says='Codex: every run would be refused: policy refused')
        (self.base / 'version').write_text('beta')
        self.assert_refused('preview', '--on', says='does not report a version')

    def test_values_that_could_widen_the_policy_are_refused(self):
        for args, says in ((('--network', '*.example.com'), 'literal host'), (('--network', 'github.com'), 'use --push'), (('--network', 'www.github.com'), 'use --push'),
                           (('--network', 'ssh.github.com'), 'use --push'),
                           (('--extra-writable', '/*'), 'literal absolute'), (('--extra-read-denied', '~/x'), 'literal absolute'),
                           (('--extra-writable', '/a, /b'), 'literal absolute'),
                           # What host.md would read back as something else.
                           *((('--extra-read-denied', f'/a{text}'), 'literal absolute')
                             for text in (' ', '\u2028## Other', '\x85- x', '\xa0', '<!--b', '-->b')),
                           (('--extra-writable', str(self.root)), 'writable path too wide')):
            with self.subTest(args=args):
                self.assert_refused('preview', '--on', *args, says=says)

    # The plugins folders: an older release that is still loaded would not deny writes there

    PLUGINS = '--extra-writable cannot contain, be or lie in the plugins folder of a recorded Claude Code install'

    def claude_install(self):
        folder = self.base / 'installs/claudealt'
        folder.mkdir(parents=True, mode=0o700)
        return folder, ('## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-03\n- Agents: claude\n'
                        f'- Claude config: default: {self.home}/.claude\n- Claude config: alt: {folder}\n\n')

    def test_an_extra_writable_folder_that_overlaps_a_plugins_folder_is_refused(self):
        alt, quota = self.claude_install()
        self.host.write_text(quota)
        for folder in (self.home, self.home / '.claude', self.home / '.claude/plugins', self.home / '.claude/plugins/cache/x',
                       alt.parent, alt, alt / 'plugins', alt / 'plugins/cache'):
            with self.subTest(folder=str(folder.relative_to(self.base))):
                error = self.assert_refused('preview', '--on', '--extra-writable', str(self.base / 'build'),
                                            '--extra-writable', str(folder), says=self.PLUGINS)
                self.assertNotIn(str(self.base), error)
        self.assertEqual(self.rows('srt'), [])
        for folder in (self.base / 'build', self.home / '.claude/plugins-old', alt.parent / 'claudealt-old'):
            with self.subTest(accepted=str(folder.relative_to(self.base))):
                self.preview('--on', '--extra-writable', str(folder))
        self.preview('--on', '--extra-read-denied', str(alt / 'plugins'))

    def test_apply_refuses_a_folder_that_an_install_recorded_after_the_preview_overlaps(self):
        alt, quota = self.claude_install()
        _, digest = self.preview('--on', '--extra-writable', str(alt.parent))
        self.host.write_text(quota)
        error = self.assert_refused('apply', '--digest', digest, '--yes', says=self.PLUGINS)
        self.assertNotIn(str(self.base), error)

    def test_a_recorded_overlapping_folder_can_be_removed_but_not_turned_on_again(self):
        alt, quota = self.claude_install()
        self.config(f'- Extra writable: {alt}\n', before=quota)
        self.assert_refused('preview', '--on', '--extra-writable', str(alt), says=self.PLUGINS)
        _, digest = self.preview('--remove')
        self.assertEqual(self.run_setup('apply', '--digest', digest, '--yes')[0], 0)
        self.assertNotIn('Extra writable', self.host.read_text())

    def test_outside_a_repository_and_on_an_unproved_platform_it_is_not_offered(self):
        os.chdir(self.base)
        self.assert_refused('preview', '--on', says='not in a git repository')
        os.chdir(self.worktree)
        self.config()
        with mock.patch.object(sp, 'PLATFORMS', ()):
            self.assert_refused('preview', '--on', says='macOS only')
            _, digest = self.preview('--remove')
            self.assertEqual(self.run_setup('apply', '--digest', digest, '--yes')[0], 0)
        self.assertEqual(self.host.read_bytes(), b'')

    # The Antigravity desktop command

    def test_the_desktop_command_is_one_safe_node_and_one_safe_desktop_script(self):
        companion, desktop, link = self.agybird / 'companion.mjs', self.agybird / 'desktop.mjs', self.base / 'desktop.mjs'
        link.symlink_to(desktop)
        for args, says in ((('--desktop-script', str(companion)), 'only `node` with agybird'),
                           (('--desktop-script', str(link)), 'a link'),
                           (('--desktop-script', 'desktop.mjs'), 'refused folder'),
                           (('--desktop-script', str(self.base / 'none/desktop.mjs')), 'missing'),
                           (('--desktop-script', str(desktop), '--desktop-node', str(self.bin / 'runner')), 'only `node`'),
                           (('--desktop-node', str(self.bin / 'node')), 'needs --desktop-script'),
                           (('--desktop-script', str(desktop), '--extra-writable', str(self.agybird)), 'a run can write')):
            with self.subTest(args=args):
                self.assert_refused('preview', '--on', *args, says=says)
        self.turn_on('--desktop-script', str(desktop))
        command = [str(self.bin / 'node'), str(desktop), '--mode', 'read']
        self.assertEqual(self.run_wrapper(*command, family='antigravity'), (3, ''))
        self.assertEqual(self.run_wrapper('timeout', '60', *command, family='antigravity')[0], 125)
        out = self.turn_on()
        self.assertIn('every desktop run is refused', out)
        self.assertEqual(self.run_wrapper(*command, family='antigravity')[0], 125)

    # Check

    def test_check_reports_each_state(self):
        self.assertEqual(self.run_setup('check'), (0, 'shared sandbox: off\n', ''))
        self.config('- Unknown: x\n')
        code, out, _ = self.run_setup('check')
        self.assertEqual(code, 1)
        self.assertIn('not valid, so runs start without it', out)
        for text, code in (('## Sandbox\n', 1), ('## Sandbox\n- Shared sandbx: on\n', 1), ('## Sandbox\n- Shared sandbox: off\n', 0),
                           ('## Sandbox\n- Shared sandbox: off\n- Shared sandbx: on\n', 1),
                           ('## Sandbox\n- Shared sandbox: on\n- Shared sandbox: off\n', 1)):
            self.host.write_text(text)
            self.assertEqual(self.run_setup('check')[0], code, text)
        self.config()
        code, out, _ = self.run_setup('check')
        self.assertEqual(code, 0, out)
        for text in ('shared sandbox: on\n', f'srt: {self.srt}, version {VERSION}\n',
                     'Claude Code: dry run passed; real run: unverified\n', 'desktop runs are refused\n'):
            self.assertIn(text, out)
        self.assert_clean()
        with mock.patch.dict(sp.RECORDED_RUNS, {'codex': 'macOS, srt 0.0.83'}):
            self.assertIn('Codex: dry run passed; real run: macOS, srt 0.0.83\n', self.run_setup('check')[1])
        (self.base / 'version').write_text('0.0.84')
        code, out, _ = self.run_setup('check')
        self.assertEqual(code, 1)
        self.assertIn(f'version 0.0.84; recorded {VERSION}', out)
        self.assertIn('Codex: every run would be refused: srt changed', out)
        with mock.patch.dict(sandbox_setup.COMMANDS, {name: 'absent-' + name for name in sandbox_setup.COMMANDS}):
            code, out, _ = self.run_setup('check')
        self.assertEqual(code, 1)
        self.assertIn('Codex: no dry run; real run: unverified\n', out)
        self.assertIn('no policy was tried', out)
        # With the right version, nothing tried is still not a pass; a recorded install of its own name is tried.
        (self.base / 'version').write_text(VERSION)
        absent = mock.patch.dict(sandbox_setup.COMMANDS, {name: 'absent-' + name for name in sandbox_setup.COMMANDS})
        with absent:
            self.assertEqual(self.run_setup('check')[0], 1)
            self.config(before='## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-03\n- Agents: codex\n'
                               f'- Codex home: default: {self.home}/.codex\n- Codex home: alt: {self.home}/.codex-alt\n\n')
            code, out, _ = self.run_setup('check')
            self.assertEqual(code, 0, out)
            self.assertIn('Codex alt: dry run passed; real run: unverified\n', out)
            (self.home / '.codex-alt').chmod(0o777)
            code, out, _ = self.run_setup('check')
            self.assertEqual(code, 1)
            self.assertIn('Codex alt: every run would be refused', out)
        self.srt.chmod(0o775)
        code, out, _ = self.run_setup('check')
        self.assertEqual(code, 1)
        self.assertIn('Every covered run is refused', out)
        self.assertIn('real run: unverified', out)
        self.source['FNL_SHARED_SANDBOX'] = 'off'
        self.assertEqual(self.run_setup('check'), (0, 'shared sandbox: off (FNL_SHARED_SANDBOX=off)\n', ''))

    def test_check_names_a_codex_config_link_the_sandbox_cannot_read(self):
        main, alt = self.two_codex_installs()
        link, line = alt / 'config.toml', 'Codex alt: its config.toml is a link the sandbox cannot read, so every run would fail; real run: unverified\n'
        for name in ('config.toml', 'other.toml'):
            (main / name).write_text('synthetic-content')
            (main / name).chmod(0o600)
        (self.base / 'open.toml').write_text('')
        for target, readable in ((main / 'config.toml', True), (self.base / 'open.toml', True),
                                 (main / 'other.toml', False), (self.home / '.ssh/missing', False)):
            with self.subTest(target.name):
                link.unlink(missing_ok=True)
                link.symlink_to(target)
                code, out, err = self.run_setup('check')
                self.assertEqual((code, err), (0 if readable else 1, ''))
                self.assertIn('Codex alt: dry run passed; real run: unverified\n' if readable else line, out)
                self.assertIn('Codex: dry run passed', out)
                self.assertNotIn(str(target), out)
                self.assertNotIn('synthetic-content', out)
        self.assert_clean()

    def test_check_names_a_worktree_whose_git_folder_is_missing(self):
        self.config()
        (self.worktree / '.git').write_text(f'gitdir: {self.base}/old-home/repo/.git/worktrees/task\n')
        code, out, err = self.run_setup('check')
        self.assertEqual((code, err), (1, ''))
        self.assertIn('Codex: every run would be refused: missing Git folder; real run: unverified\n', out)
        self.assertNotIn('old-home', out)

    def test_doctor_reports_the_same_without_running_anything(self):
        def row():
            with mock.patch.dict(os.environ, self.source, clear=True):
                state, rows = checkup.sandbox_evidence()
            return (state, *((item['status'], item['reason']) for item in rows))
        self.assertEqual(row(), ('off',))
        self.config('- Unknown: x\n')
        state, (status, text) = row()
        self.assertEqual((state, status), ('off', 'missing'))
        self.assertIn('start without it', text)
        self.config(f'- Antigravity desktop: {self.bin}/node, {self.agybird}/desktop.mjs\n')
        state, (status, text) = row()
        self.assertEqual((state, status), ('on', 'unverified'))
        self.assertIn('claude unverified, codex unverified, antigravity unverified', text)
        (self.agybird / 'desktop.mjs').unlink()
        self.assertIn('Antigravity desktop command is missing', row()[1][1])
        self.srt.chmod(0o775)
        self.assertIn('recorded srt is missing', row()[1][1])
        self.assertIn('codex unverified', row()[1][1])
        self.script(self.srt, '#!\n')
        self.assertIn('recorded srt is missing', row()[1][1])
        with mock.patch.object(sp, 'PLATFORMS', ()):
            self.assertIn('refused on this platform', row()[1][1])
        self.source['FNL_SHARED_SANDBOX'] = 'off'
        self.assertEqual(row(), ('off',))
        self.assertEqual(self.rows('srt'), [])


if __name__ == '__main__':
    unittest.main()
