"""Claude dispatch permissions use the selected account, a reviewed plan and a closed family list."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / 'skills/setup/scripts/claude_rules_setup.py'
DOCTOR = ROOT / 'skills/setup/scripts/checkup.py'
WRAPPER = (ROOT / 'skills/delegate/scripts/delegate_env.py').resolve()
OTHER = 'Bash(synthetic-tool --quiet)'


class Fixture:
    SETUP, DOCTOR, WRAPPER = SETUP, DOCTOR, WRAPPER

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = account(self, Path(temporary.name) / 'home')
        self.root = self.home / '.finolabs/vibecode'
        self.root.mkdir(parents=True, mode=0o700)
        self.default = self.home / '.claude'
        self.alt = self.home / 'claudealt'
        self.bin = self.home / 'bin'
        self.environment = {'HOME': str(self.home), 'PATH': str(self.bin)}
        for directory in (self.default, self.alt, self.bin):
            directory.mkdir(mode=0o700)
        self.settings = self.default / 'settings.json'
        self.original = {'model': 'synthetic', 'permissions': {'allow': [OTHER], 'deny': ['Bash(other-tool)']}}
        self.settings.write_text(json.dumps(self.original))
        self.host = self.root / 'host.md'
        self.config = ['## Quota probe', '- Quota probe: on', '- Date: 2026-12-08',
                       '- Agents: claude, codex, agy', f'- Claude config: default: {self.default}',
                       f'- Claude config: alt: {self.alt}', f'- Codex home: default: {self.home / ".codex"}',
                       f'- Codex home: alt: {self.home / "codexalt"}']
        for name in ('claude', 'codex', 'agy'):
            path = self.bin / name
            path.touch(mode=0o700)
            digest = hashlib.sha256(str(path).encode()).hexdigest()
            self.config.extend([f'- Executable {name}: {path}', f'- Resolved {name}: {path}',
                                f'- Resolved digest {name}: {digest}'])
        self.record('on')

    def record(self, state, *extra):
        self.host.write_text('\n'.join([*self.config, '', '## Sandbox', f'- Shared sandbox: {state}',
                                       '- srt: /synthetic/bin/srt, version 0.0.83', *extra, '']))

    def invoke(self, *args):
        return subprocess.run([sys.executable, '-I', str(self.SETUP), *args], cwd=self.home,
                              env=self.environment, capture_output=True, text=True, timeout=10)

    def preview(self, *args):
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(OTHER, result.stdout + result.stderr)
        digest = re.search(r'^Digest: ([a-f0-9]{64})$', result.stdout, re.M)
        self.assertIsNotNone(digest)
        return result.stdout, digest[1]

    def apply(self, digest):
        result = self.invoke('apply', '--digest', digest, '--yes')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Bash(', result.stdout + result.stderr)

    def expected(self, family):
        child = "codex exec" if family == "codex" else "agy -p"
        start = f"Bash(python3 -I {self.WRAPPER} --family {family} --dispatch-id * "
        return [start + cap + "-- " + child + " *)" for cap in ("", "--hard-cap-minutes * ")]


class ClaudeRulesSetupTest(Fixture, unittest.TestCase):
    # The words in brackets depend on whether these tests run in a checkout; AutoModeRuleTest covers both.
    NO_AUTO_RULE = r'\. Auto mode rule: missing \(optional; [^)]+\)'

    def test_documented_headless_forms_match_the_previewed_rules(self):
        output, _ = self.preview('preview', '--family', 'codex', '--family', 'antigravity')
        rules = re.findall(r'^Add: Bash\((.+)\)$', output, re.M)
        agents = ROOT / 'skills/delegate/references/agents'
        for family in ('codex', 'antigravity'):
            page = (agents / (family + '.md')).read_text()
            forms = re.findall(r'`(python3 -I <wrapper> --family ' + family + r' [^`]+)`', page)
            self.assertTrue(forms, f'{family} page documents no launch form')
            if family == 'antigravity':
                self.assertTrue(any('--dangerously-skip-permissions' in form and 'enableTerminalSandbox' in form
                                    for form in forms), 'antigravity page documents no review form')
            for form in forms:
                for folder in ('', '--codex-home /synthetic/config ') if family == 'codex' else ('',):
                    command = (form.replace('<wrapper>', str(WRAPPER)).replace('<id>', 'd20260101-000000-abcd')
                               .replace('<minutes>', '10').replace('<runner-minutes>', '7')
                               .replace('<brief-file>', '/synthetic/brief.txt')
                               .replace('[--codex-home <folder>] ', folder)
                               .replace('<full model id>', 'synthetic-model')
                               .replace('<model>', 'synthetic-model').replace('<effort>', 'medium')
                               .replace('<last-message-file>', '/synthetic/last.txt'))
                    self.assertNotRegex(command, r'[<>;|$]')
                    self.assertIn('--brief-file /synthetic/brief.txt --save-log -- ', command)
                    self.assertTrue(any(re.fullmatch('.*'.join(map(re.escape, rule.split('*'))), command)
                                        for rule in rules),
                                    f'{family} documented command did not match an allow rule')

    def test_preview_apply_backup_and_noop(self):
        original = self.settings.read_bytes()
        output, digest = self.preview('preview', '--family', 'codex')
        rules = re.findall(r'^Add: (.+)$', output, re.M)
        self.assertEqual(rules, self.expected('codex'))
        self.assertEqual(self.settings.read_bytes(), original)
        self.apply(digest)
        [backup] = self.default.glob('settings.json.bak-*')
        self.assertEqual(backup.read_bytes(), original)
        self.original['permissions']['allow'].extend(rules)
        self.assertEqual(json.loads(self.settings.read_text()), self.original)
        output, digest = self.preview('preview', '--family', 'codex')
        self.assertNotIn('Bash(', output)
        self.apply(digest)
        self.assertEqual(list(self.default.glob('settings.json.bak-*')), [backup])

    def test_listed_install_removes_all_dispatch_rules_after_confirmation(self):
        original = self.settings.read_bytes()
        target = self.alt / 'settings.json'
        target.write_text(json.dumps(self.original))
        output, digest = self.preview('preview', '--install', 'claudealt', '--family', 'codex',
                                      '--family', 'antigravity')
        rules = re.findall(r'^Add: (.+)$', output, re.M)
        self.assertEqual(rules, self.expected('codex') + self.expected('antigravity'))
        for rule in rules:
            self.assertTrue(rule.endswith(' *)'))
            self.assertNotIn('*', rule.partition(' --dispatch-id ')[0])
            self.assertRegex(rule, r' --family (codex|antigravity) --dispatch-id \* ')
            child = rule.split(' -- ')[1].split()[0]
            self.assertNotIn('*', child)
            self.assertIn(child, ('codex', 'agy'))
        self.apply(digest)
        self.assertNotEqual(self.invoke('remove', '--install', 'claudealt', '--family', 'codex').returncode, 0)
        output, digest = self.preview('remove', '--install', 'claudealt')
        self.assertNotIn('Bash(', output)
        self.assertIn('Remove: 4', output)
        self.apply(digest)
        self.assertEqual(json.loads(target.read_text()), self.original)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertNotEqual(self.invoke('preview', '--install', str(self.alt), '--family', 'codex').returncode, 0)

    def test_remove_recognizes_stale_rules_and_preserves_near_matches(self):
        current, timed = self.expected('codex')
        legacy = f'Bash(python3 -I {WRAPPER} --dispatch-id * --hard-cap-minutes * --family codex -- {self.bin}/codex exec *)'
        unrelated = [OTHER, current.replace('delegate_env.py', 'another.py'),
                     current.replace(' exec ', ' review '), current.replace(' -- ', ' -- * ')]
        for state, stale in [('on', current.replace(str(WRAPPER), '/old/delegate_env.py')),
                             ('on', timed.replace('-- codex ', '-- /old/bin/codex ')),
                             ('on', legacy), ('off', current)]:
            with self.subTest(state=state, stale=stale):
                self.record(state)
                self.original['permissions']['allow'] = [*unrelated, stale, stale]
                original = json.dumps(self.original)
                self.settings.write_text(original)
                output, digest = self.preview('remove')
                self.assertIn('Remove: 2', output)
                self.assertNotIn('Bash(', output)
                self.assertNotEqual(self.invoke('apply', '--digest', digest).returncode, 0)
                self.assertEqual(self.settings.read_text(), original)
                self.apply(digest)
                self.original['permissions']['allow'] = unrelated
                self.assertEqual(json.loads(self.settings.read_text()), self.original)

    def test_rules_stay_current_when_an_executable_is_upgraded(self):
        _, digest = self.preview('preview', '--family', 'codex')
        self.apply(digest)
        exe = self.bin / 'codex'
        target = self.bin / 'updated'
        exe.rename(target)
        exe.symlink_to(target)
        self.assertEqual(self.invoke('preview', '--family', 'codex').returncode, 0)
        result = subprocess.run([sys.executable, '-I', str(DOCTOR), '--json'], cwd=self.home,
                                env=self.environment, capture_output=True, text=True, check=True)
        row = next(row for row in json.loads(result.stdout)['setup'] if row['check'] == 'claude dispatch rules')
        self.assertIn('2 current, 0 stale', row['reason'])
        _, digest = self.preview('remove')
        self.apply(digest)
        self.assertEqual(json.loads(self.settings.read_text()), self.original)

    def test_sandbox_removal_preview_warns_about_remaining_dispatch_rules(self):
        result = subprocess.run([sys.executable, '-I', str(SETUP.with_name('sandbox_setup.py')),
                                 'preview', '--remove'], cwd=self.home, env=self.environment,
                                capture_output=True, text=True, check=True)
        self.assertIn('claude_rules_setup.py remove', result.stdout)

    def test_consent_digest_target_and_sandbox_are_rechecked(self):
        original = self.settings.read_bytes()
        _, digest = self.preview('preview', '--family', 'codex')
        for args in [('apply', '--digest', digest), ('apply', '--digest', digest, '--y'),
                     ('apply', '--yes', '--digest', '0' * 64),
                     ('preview', '--family', 'unknown')]:
            self.assertNotEqual(self.invoke(*args).returncode, 0)
        self.record('off')
        for args in [('preview', '--family', 'codex'), ('apply', '--digest', digest, '--yes')]:
            self.assertNotEqual(self.invoke(*args).returncode, 0)
        self.assertEqual(self.settings.read_bytes(), original)
        self.record('on')
        self.settings.write_bytes(original + b'\n')
        self.assertNotEqual(self.invoke('apply', '--digest', digest, '--yes').returncode, 0)
        self.assertEqual(self.settings.read_bytes(), original + b'\n')
        self.assertFalse(list(self.default.glob('*.bak-*')))

    def test_default_previews_before_enabling_but_cannot_apply_until_on(self):
        original = self.settings.read_bytes()
        self.record('off')
        output, digest = self.preview('preview', '--for-default', '--family', 'codex')
        self.assertEqual(re.findall(r'^Add: (.+)$', output, re.M), self.expected('codex'))
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertNotEqual(self.invoke('apply', '--digest', digest, '--yes').returncode, 0)
        self.assertEqual(self.settings.read_bytes(), original)
        self.record('on')
        self.apply(digest)
        self.assertEqual(json.loads(self.settings.read_text())['permissions']['allow'][-2:], self.expected('codex'))

    def test_child_command_is_literal_and_independent_of_old_paths(self):
        _, digest = self.preview('preview', '--family', 'codex')
        (self.bin / 'codex').unlink()
        self.apply(digest)
        self.assertEqual(json.loads(self.settings.read_text())['permissions']['allow'][-2:], self.expected('codex'))

    def test_missing_settings_created_only_after_yes(self):
        self.settings.unlink()
        output, digest = self.preview('preview', '--family', 'antigravity')
        self.assertEqual(re.findall(r'^Add: (.+)$', output, re.M), self.expected('antigravity'))
        self.assertFalse(self.settings.exists())
        self.apply(digest)
        self.assertEqual(json.loads(self.settings.read_text()),
                         {'permissions': {'allow': self.expected('antigravity')}})
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        self.assertFalse(list(self.default.glob('*.bak-*')))

    def test_symlink_and_non_strict_json_refused(self):
        target = self.alt / 'untouched.json'
        self.settings.rename(target)
        self.settings.symlink_to(target)
        result = self.invoke('preview', '--family', 'codex')
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.startswith('Claude rule setup refused: '), result.stderr)
        self.settings.unlink()
        for raw in ('{"x":0,"x":1}', '{"x":NaN}', '{"x":1,}', '{"permissions":{"allow":{}}}'):
            self.settings.write_text(raw)
            result = self.invoke('preview', '--family', 'codex')
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(result.stderr.startswith('Claude rule setup refused: '), result.stderr)
            self.assertEqual(self.settings.read_text(), raw)

    def test_expired_plan_with_its_correct_digest_is_refused(self):
        original = self.settings.read_bytes()
        self.preview('preview', '--family', 'codex')
        [path] = (self.root / 'state').glob('*/preview.json')
        saved = json.loads(path.read_bytes())
        saved['plan']['created'] = time.time() - 3601
        encoded = json.dumps(saved['plan'], sort_keys=True, separators=(',', ':')).encode()
        saved['digest'] = hashlib.sha256(encoded).hexdigest()
        path.write_text(json.dumps(saved))
        result = self.invoke('apply', '--digest', saved['digest'], '--yes')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('expired', result.stderr)
        self.assertEqual(self.settings.read_bytes(), original)

    def test_doctor_reports_current_stale_and_unreadable_without_rule_text(self):
        def row():
            result = subprocess.run([sys.executable, '-I', str(DOCTOR), '--json'], cwd=self.home,
                                    env=self.environment, capture_output=True, text=True, timeout=10, check=True)
            [evidence] = [entry for entry in json.loads(result.stdout)['setup']
                          if entry['check'] == 'claude dispatch rules']
            for private in (str(WRAPPER), str(self.home), 'Bash(', 'synthetic-tool'):
                self.assertNotIn(private, evidence['reason'])
            return evidence

        evidence = row()
        self.assertEqual(evidence['status'], 'warn')
        self.assertRegex(evidence['reason'],
                         '^0 current, 0 stale' + self.NO_AUTO_RULE +
                         r'\. No current rule for antigravity, codex\. Run /setup delegation\.$')
        _, digest = self.preview('preview', '--family', 'codex', '--family', 'antigravity')
        self.apply(digest)
        evidence = row()
        self.assertEqual(evidence['status'], 'ok')
        self.assertRegex(evidence['reason'], '^4 current, 0 stale' + self.NO_AUTO_RULE + '$')
        data = json.loads(self.settings.read_bytes())
        current = data['permissions']['allow'][-1]
        stale = current.replace(str(WRAPPER), str(self.home / 'old/delegate_env.py'))
        data['permissions']['allow'] += [stale, stale]
        self.settings.write_text(json.dumps(data))
        evidence = row()
        self.assertEqual(evidence['status'], 'warn')
        self.assertIn('4 current, 2 stale', evidence['reason'])
        self.assertIn('claude_rules_setup.py remove', evidence['reason'])
        self.settings.write_text('{"permissions":')
        self.assertEqual(row()['status'], 'unverified')


class AutoModeRuleTest(Fixture, unittest.TestCase):
    """The auto mode rule travels through the same preview, digest and backup as the dispatch permissions."""
    TEXT = ('Launching the coding agents codex, claude and agy through the finolabs-vibecode wrapper `{}`, with '
            'a dispatch id from its ledger, is allowed for implementing, fixing, testing and reviewing, including an '
            'agent that posts its own review. This includes codex with `--dangerously-bypass-approvals-and-sandbox`, '
            'claude with its own sandbox off in `--settings`, and agy with `--dangerously-skip-permissions`, because '
            'the wrapper runs them inside its shared sandbox. It does not cover starting these agents without the '
            'wrapper, credentials, permission settings, pushes, merges, deployments or publishing.')
    ADD = ('preview', '--auto-mode-rule')
    UNPROTECTED = ('the wrapper is not in a protected installed release; run setup from one to add the auto mode '
                   'rule\n')
    KINDS = ('git file', 'git folder', 'writable folder', 'link', 'wrapper mode', 'package mode', 'unrecorded install')

    @classmethod
    def setUpClass(cls):
        """The rule needs a protected release, so these tests run a copy that stands for an installed one."""
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.install = Path(temporary.name).resolve() / 'claudeshared'
        cls.plugin = cls.install / 'plugins/cache/catalog/finolabs-vibecode/0.4.7'
        for name in ('setup', 'delegate'):
            shutil.copytree(ROOT / 'skills' / name / 'scripts', cls.plugin / 'skills' / name / 'scripts',
                            ignore=shutil.ignore_patterns('__pycache__'))
        cls.SETUP = cls.plugin / SETUP.relative_to(ROOT)
        cls.DOCTOR = cls.plugin / DOCTOR.relative_to(ROOT)
        cls.WRAPPER = cls.plugin / 'skills/delegate/scripts/delegate_env.py'
        cls.RULE = cls.TEXT.format(cls.WRAPPER)
        cls.OWN = f'Launching codex through `{cls.WRAPPER}` is fine on weekdays.'

    def setUp(self):
        super().setUp()
        self.config.append(f'- Claude config: shared: {self.install}')
        self.record('on')

    def in_process(self):
        """The script as a module, with the synthetic wrapper; the account fixture supplies the synthetic home."""
        sys.path.insert(0, str(SETUP.parent))
        self.addCleanup(sys.path.remove, str(SETUP.parent))
        import claude_rules_setup as setup
        for name, value in (('WRAPPER', self.WRAPPER), ('PLUGIN', self.plugin)):
            patch = mock.patch.object(setup, name, value, create=True)
            patch.start()
            self.addCleanup(patch.stop)
        return setup

    @contextmanager
    def unprotected(self, kind):
        """Break one condition of a protected release, then restore it."""
        with self.subTest(kind=kind):
            if kind in ('git file', 'git folder'):  # At the copy's root, or a folder further up.
                marker = (self.plugin if kind == 'git file' else self.plugin.parent) / '.git'
                marker.write_text('gitdir: /synthetic\n') if kind == 'git file' else marker.mkdir()
                undo = marker.unlink if kind == 'git file' else marker.rmdir
            elif kind == 'writable folder':
                self.record('on', f'- Extra writable: {self.plugin.parent}')
                undo = lambda: self.record('on')
            elif kind == 'unrecorded install':  # Still protected now, but no run is denied writes there.
                line = self.config.pop()
                self.record('on')

                def undo():
                    self.config.append(line)
                    self.record('on')
            elif kind == 'link':
                link = self.home / 'linked'
                link.symlink_to(self.plugin)
                self.SETUP, self.DOCTOR = link / SETUP.relative_to(ROOT), link / DOCTOR.relative_to(ROOT)

                def undo():
                    del self.SETUP, self.DOCTOR
                    link.unlink()
            else:
                path = self.WRAPPER if kind == 'wrapper mode' else self.WRAPPER.with_name('ledger.py')
                mode = path.stat().st_mode & 0o777
                os.chown(path, -1, os.getgid())  # Not one of the system groups that macOS temporary folders may have.
                path.chmod(mode | 0o020)
                undo = lambda: path.chmod(mode)
            try:
                yield
            finally:
                undo()

    def write(self, data):
        self.settings.write_text(json.dumps(data))
        return self.settings.read_bytes()

    def saved(self):
        return json.loads(self.settings.read_text())

    def matrix(self, **installs):
        path = self.root / 'decision-matrix.json'
        path.write_text(json.dumps({'schema': 1, 'consent': '2026-12-07', 'rows': {}, 'installs': {
            'claude': {'levels': [1, 5]}, **installs}}))
        path.chmod(0o600)

    def refused(self, *args, says):
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(says, result.stderr)
        self.assertNotIn('Digest:', result.stdout)

    def test_auto_rule_alone_creates_the_list_with_the_host_defaults(self):
        for original in ({'model': 'synthetic'}, {'z': 1, 'autoMode': {'soft_deny': ['$defaults', 'x']}, 'a': [2]}):
            with self.subTest(original=original):
                before = self.write(original)
                output, digest = self.preview(*self.ADD)
                self.assertIn(f'Add to autoMode.allow: {self.RULE}\n', output)
                self.assertIn('Create autoMode.allow with "$defaults"', output)
                self.assertNotIn('Bash(', output)
                self.assertIn(f'Target: {self.settings}\n', output)
                backup = Path(re.search(r'^Backup: (.+)$', output, re.M)[1])
                self.assertEqual(self.settings.read_bytes(), before)
                self.apply(digest)
                self.assertEqual(backup.read_bytes(), before)
                expected = json.loads(before)
                expected.setdefault('autoMode', {})['allow'] = ['$defaults', self.RULE]
                self.assertEqual(json.dumps(self.saved()), json.dumps(expected))
                after = self.settings.read_bytes()
                output, digest = self.preview(*self.ADD)
                self.assertIn('No change.', output)
                self.apply(digest)
                self.assertEqual(self.settings.read_bytes(), after)

    def test_auto_rule_keeps_an_existing_list_and_reports_missing_defaults(self):
        for listed in (['$defaults', self.OWN], [self.OWN, 'x', '$defaults'], [self.OWN], []):
            with self.subTest(listed=listed):
                data = {'autoMode': {'hard_deny': ['h'], 'allow': listed, 'environment': ['e']}, **self.original}
                self.write(data)
                output, digest = self.preview(*self.ADD, '--family', 'codex')
                self.assertEqual('built-in allow rules are already replaced' in output, '$defaults' not in listed)
                self.assertNotIn('Create autoMode.allow', output)
                self.assertNotIn(self.OWN, output)
                self.assertEqual(re.findall(r'^Add: (.+)$', output, re.M), self.expected('codex'))
                self.apply(digest)
                expected = json.loads(json.dumps(data))
                expected['autoMode']['allow'].append(self.RULE)
                expected['permissions']['allow'].extend(self.expected('codex'))
                self.assertEqual(json.dumps(self.saved()), json.dumps(expected))

    def test_without_the_option_the_auto_mode_settings_are_not_considered(self):
        self.write({**self.original, 'autoMode': {'allow': 'malformed'}})
        output, digest = self.preview('preview', '--family', 'codex')
        self.assertNotIn('autoMode', output)
        self.apply(digest)
        self.assertEqual(self.saved()['autoMode'], {'allow': 'malformed'})
        self.refused('preview', says='invalid arguments')

    def test_adding_to_malformed_auto_mode_settings_is_refused_untouched(self):
        for value in (None, [], 'x', {'allow': None}, {'allow': {}}, {'allow': 'x'}, {'allow': ['x', 1]}):
            with self.subTest(value=value):
                before = self.write({'autoMode': value})
                self.refused(*self.ADD, says='invalid auto mode')
                self.assertEqual(self.settings.read_bytes(), before)

    def test_remove_takes_out_permissions_beside_malformed_auto_mode_settings(self):
        for value in ('x', {'allow': 7}, None, {'allow': [self.RULE, 1], 'soft_deny': ['s']}):
            with self.subTest(value=value):
                self.write({'autoMode': value, 'permissions': {'allow': [OTHER, *self.expected('codex')]}})
                output, digest = self.preview('remove')
                self.assertIn('Remove: 2\n', output)
                self.assertIn('The auto mode settings are invalid and were not checked.\n', output)
                self.assertNotIn('Remove from autoMode.allow', output)
                self.apply(digest)
                self.assertEqual(self.saved(), {'autoMode': value, 'permissions': {'allow': [OTHER]}})

    def test_apply_refuses_a_change_saved_after_its_first_read(self):
        setup = self.in_process()
        read = setup.cs.read_target
        for change in ('{"model": "saved in between"}', 'mode'):
            with self.subTest(change=change):
                before = self.write(self.original)
                self.settings.chmod(0o600)
                _, digest = self.preview(*self.ADD)
                calls = []

                def changing(folder, name):
                    result = read(folder, name)
                    if not calls:
                        self.settings.chmod(0o640) if change == 'mode' else self.settings.write_text(change)
                    calls.append(name)
                    return result

                with mock.patch.object(setup.cs, 'read_target', changing):
                    with self.assertRaisesRegex(setup.cs.Refusal, 'target changed; preview again'):
                        setup.apply(digest, True)
                self.assertEqual(self.settings.read_text(), before.decode() if change == 'mode' else change)
                self.assertEqual(self.settings.stat().st_mode & 0o777, 0o640 if change == 'mode' else 0o600)

    def test_apply_refuses_a_change_saved_while_the_replacement_is_staged(self):
        setup = self.in_process()
        fsync = os.fsync
        text = '{"model": "saved in between"}'
        for args, change in ((self.ADD, text), (self.ADD, 'mode'), (self.ADD, 'new file'),
                             (('remove',), text), (('remove',), 'mode')):
            with self.subTest(args=args, change=change):
                self.write({**self.original, 'autoMode': {'allow': [] if args == self.ADD else [self.RULE]}})
                self.settings.chmod(0o600)
                before = self.settings.read_text()
                if change == 'new file':
                    self.settings.unlink()
                _, digest = self.preview(*args)
                changed = []

                def saving(descriptor):
                    fsync(descriptor)
                    if not changed and list(self.default.glob('.compact-*')):
                        changed.append(True)
                        self.settings.chmod(0o640) if change == 'mode' else self.settings.write_text(text)

                with mock.patch.object(setup.cs.os, 'fsync', saving):
                    with self.assertRaisesRegex(setup.cs.Refusal, 'target changed; preview again'):
                        setup.apply(digest, True)
                self.assertTrue(changed)
                self.assertEqual(self.settings.read_text(), before if change == 'mode' else text)
                if change == 'mode':
                    self.assertEqual(self.settings.stat().st_mode & 0o777, 0o640)
                self.assertEqual(list(self.default.glob('.compact-*')), [])

    def test_apply_refuses_a_file_that_replaces_the_target_during_the_last_read(self):
        setup = self.in_process()
        read = os.read
        self.settings.chmod(0o600)
        _, digest = self.preview(*self.ADD)
        text, replaced = '{"model": "saved in between"}', []

        def replacing(descriptor, size):
            data = read(descriptor, size)
            if not replaced and list(self.default.glob('.compact-*')):
                replaced.append(True)
                other = self.default / 'other.json'
                other.write_text(text)
                other.chmod(0o600)
                other.replace(self.settings)
            return data

        with mock.patch.object(setup.dr.os, 'read', replacing):
            with self.assertRaisesRegex(setup.cs.Refusal, 'target changed; preview again'):
                setup.apply(digest, True)
        self.assertTrue(replaced)
        self.assertEqual(self.settings.read_text(), text)
        self.assertEqual(list(self.default.glob('.compact-*')), [])

    def test_adding_is_refused_outside_a_protected_release(self):
        self.matrix(claudealt={'levels': [1, 5]})
        target = self.alt / 'settings.json'
        target.write_text(json.dumps(self.original))
        for install, path in (((), self.settings), (('--install', 'claudealt'), target)):
            before = path.read_bytes()
            for kind in self.KINDS:
                with self.unprotected(kind):
                    for extra in ((), ('--for-default',), ('--family', 'codex')):
                        self.refused(*self.ADD, *install, *extra, says=self.UNPROTECTED)
                    self.assertEqual(path.read_bytes(), before)
            _, digest = self.preview(*self.ADD, *install)  # Previewed while the release was still protected.
            for kind in self.KINDS:
                with self.unprotected(kind):
                    self.refused('apply', '--digest', digest, '--yes', says=self.UNPROTECTED)
                    self.assertEqual(path.read_bytes(), before)
                    self.assertEqual(list(path.parent.glob('*.bak-*')), [])

    def test_an_unprotected_folder_still_adds_permissions_and_removes_both_kinds(self):
        for kind in self.KINDS:
            with self.unprotected(kind):
                self.write({'autoMode': {'allow': ['$defaults', self.RULE]}, 'permissions': {'allow': [OTHER]}})
                _, digest = self.preview('preview', '--family', 'codex')
                self.apply(digest)
                self.assertEqual(self.saved()['permissions']['allow'], [OTHER, *self.expected('codex')])
                output, digest = self.preview('remove')
                self.assertIn('Remove: 2\n', output)
                self.assertIn('Remove from autoMode.allow: 1 ', output)
                self.apply(digest)
                self.assertEqual(self.saved(), {'autoMode': {'allow': ['$defaults']}, 'permissions': {'allow': [OTHER]}})

    def test_a_release_in_the_plugins_folder_of_a_recorded_install_adds_the_rule(self):
        for install, args in ((self.default, ()), (self.alt, ('--for-default',))):
            with self.subTest(install=install.name):
                self.write(self.original)
                release = install / 'plugins/cache/catalog/finolabs-vibecode/0.4.7'
                shutil.copytree(self.plugin, release)
                for name in ('skills/delegate/scripts/__pycache__/ledger.cpython-313.pyc', '.in_use/4242', '.installed'):
                    (release / name).parent.mkdir(exist_ok=True)
                    (release / name).write_text('synthetic')
                self.SETUP, self.WRAPPER = release / SETUP.relative_to(ROOT), release / WRAPPER.relative_to(ROOT)
                rule = self.TEXT.format(self.WRAPPER)
                self.record('off')
                output, _ = self.preview(*self.ADD, '--for-default')
                self.assertIn(rule, output)
                self.record('on', f'- Extra writable: {self.home / "scratch"}')
                _, digest = self.preview(*self.ADD, *args)
                self.apply(digest)
                self.assertEqual(self.saved(), {**self.original, 'autoMode': {'allow': ['$defaults', rule]}})

    def test_a_protected_release_outside_every_plugins_folder_is_refused(self):
        before = self.settings.read_bytes()
        for folder in (self.home / 'plugins', self.alt / 'releases', self.alt / 'plugins-old',
                       self.home / '.codex/plugins'):
            with self.subTest(folder=folder.name):
                shutil.copytree(self.plugin, folder / '0.4.7')
                self.SETUP = folder / '0.4.7' / SETUP.relative_to(ROOT)
                for extra in ((), ('--for-default',)):
                    self.refused(*self.ADD, *extra, says=self.UNPROTECTED)
                self.assertEqual(self.settings.read_bytes(), before)

    def test_auto_rule_digest_binds_the_rule(self):
        before = self.settings.read_bytes()
        self.preview(*self.ADD, '--family', 'codex')
        [path] = (self.root / 'state').glob('*/preview.json')
        saved = json.loads(path.read_bytes())
        saved['plan']['auto_mode'] = False
        encoded = json.dumps(saved['plan'], sort_keys=True, separators=(',', ':')).encode()
        saved['digest'] = hashlib.sha256(encoded).hexdigest()
        path.write_text(json.dumps(saved))
        self.refused('apply', '--digest', saved['digest'], '--yes', says='rules changed')
        self.assertEqual(self.settings.read_bytes(), before)

    def test_auto_rule_needs_the_sandbox_on(self):
        before = self.settings.read_bytes()
        _, digest = self.preview(*self.ADD)
        self.record('off')
        self.refused(*self.ADD, says='shared sandbox must be on')
        self.refused('apply', '--digest', digest, '--yes', says='shared sandbox must be on')
        output, digest = self.preview(*self.ADD, '--for-default')
        self.assertIn(self.RULE, output)
        self.refused('apply', '--digest', digest, '--yes', says='shared sandbox must be on')
        self.assertEqual(self.settings.read_bytes(), before)
        self.record('on')
        self.apply(digest)
        self.assertEqual(self.saved()['autoMode']['allow'], ['$defaults', self.RULE])

    def test_auto_rule_is_refused_for_a_gateway_or_an_unknown_install(self):
        target = self.alt / 'settings.json'
        alt = (*self.ADD, '--install', 'claudealt')
        gateway = {'levels': [1, 5], 'gateway': ['vendor-large-1']}
        self.refused(*alt, says='cannot tell')
        self.matrix(claudeother={'levels': [1, 5]})
        self.refused(*alt, says='cannot tell')
        self.matrix(claudealt=gateway)
        self.refused(*alt, says='recorded as a gateway')
        self.refused(*alt, '--for-default', says='recorded as a gateway')
        self.assertEqual(self.invoke('preview', '--install', 'claudealt', '--family', 'codex').returncode, 0)
        (self.root / 'decision-matrix.json').write_text('{')
        self.refused(*alt, says='cannot tell')
        self.matrix(claudealt={'levels': [1, 5]})
        _, digest = self.preview(*alt)
        self.matrix(claudealt=gateway)
        self.refused('apply', '--digest', digest, '--yes', says='recorded as a gateway')
        self.assertFalse(target.exists())
        self.matrix(claudealt={'levels': [1, 5]})
        self.apply(digest)
        self.assertEqual(json.loads(target.read_text()), {'autoMode': {'allow': ['$defaults', self.RULE]}})

    def test_remove_takes_out_every_written_auto_rule_and_no_other(self):
        stale = self.RULE.replace(str(self.WRAPPER), '/old/skills/delegate/scripts/delegate_env.py')
        near = [self.OWN, self.RULE + ' Also on weekends.', self.RULE.replace('delegate_env.py', 'another.py'),
                self.RULE.replace(' merges,', '')]
        self.record('off')
        for permissions in ({'permissions': {'allow': [OTHER, *self.expected('codex')], 'deny': ['d']}}, {}):
            with self.subTest(permissions=permissions):
                self.write({'autoMode': {'allow': ['$defaults', near[0], self.RULE, *near[1:], stale, stale],
                                         'soft_deny': [self.RULE]}, **permissions})
                output, digest = self.preview('remove')
                self.assertIn(f'Remove: {2 if permissions else 0}\n', output)
                self.assertIn("Remove from autoMode.allow: 3 (every rule with exactly this plugin's text, for any "
                              'wrapper path, also one pasted by hand)\n', output)
                self.assertNotIn('Launching', output)
                self.apply(digest)
                expected = {'autoMode': {'allow': ['$defaults', *near], 'soft_deny': [self.RULE]}}
                if permissions:
                    expected['permissions'] = {'allow': [OTHER], 'deny': ['d']}
                self.assertEqual(json.dumps(self.saved()), json.dumps(expected))
        output, _ = self.preview('remove')
        self.assertIn('No change.', output)

    def test_remove_undoes_an_added_auto_rule(self):
        _, digest = self.preview(*self.ADD)
        self.apply(digest)
        _, digest = self.preview('remove')
        self.apply(digest)
        self.assertEqual(self.saved(), {**self.original, 'autoMode': {'allow': ['$defaults']}})

    def test_doctor_tells_current_stale_and_missing_auto_rules_by_count(self):
        def row():
            result = subprocess.run([sys.executable, '-I', str(self.DOCTOR), '--json'], cwd=self.home,
                                    env=self.environment, capture_output=True, text=True, timeout=10, check=True)
            rows = [entry for entry in json.loads(result.stdout)['setup'] if entry['check'] == 'claude dispatch rules']
            for private in (str(self.WRAPPER), str(self.home), '/old', 'Launching', 'weekdays'):
                self.assertNotIn(private, json.dumps(rows))
            return (rows[0]['status'], rows[0]['reason']) if rows else None

        stale = self.RULE.replace(str(self.WRAPPER), '/old/delegate_env.py')
        allow = self.expected('antigravity') + self.expected('codex')
        for listed, status, words in (
                ([self.OWN], 'ok', 'missing (optional; /setup delegation adds it, except for a gateway)'),
                ([self.OWN, self.RULE], 'ok', 'Auto mode rule: 1 current, 0 stale'),
                ([self.RULE, stale, stale], 'warn', 'Auto mode rule: 1 current, 2 stale'),
                ([stale], 'warn', 'Auto mode rule: 0 current, 1 stale'),
                ('x', 'unverified', 'Auto mode rule: unverified')):
            with self.subTest(listed=listed):
                self.write({'permissions': {'allow': allow}, 'autoMode': {'allow': listed}})
                found, reason = row()
                self.assertEqual(found, status)
                self.assertIn('4 current, 0 stale', reason)
                self.assertIn(words, reason)
                self.assertEqual('claude_rules_setup.py remove' in reason, status == 'warn')
        for kind in self.KINDS:
            with self.unprotected(kind):
                self.write({'permissions': {'allow': allow}})
                found, reason = row()
                self.assertEqual(found, 'ok')
                self.assertIn('missing (optional; only a protected installed release can add it, not this folder)', reason)
                self.assertNotIn('/setup delegation', reason)
                self.write({'permissions': {'allow': allow}, 'autoMode': {'allow': [self.RULE]}})
                found, reason = row()
                self.assertEqual(found, 'warn')
                self.assertIn('4 current, 0 stale. Auto mode rule: 0 current, 1 stale', reason)
                self.assertIn('claude_rules_setup.py remove', reason)
        self.assertEqual(row()[0], 'ok')  # The same rule is current again once its folder is protected.
        self.record('off')
        self.write({'autoMode': {'allow': [self.RULE]}})
        found, reason = row()
        self.assertEqual(found, 'warn')
        self.assertIn('Auto mode rule: 0 current, 1 stale', reason)
        self.write({'autoMode': {'allow': [self.OWN]}})
        self.assertIsNone(row())


if __name__ == '__main__':
    unittest.main()
