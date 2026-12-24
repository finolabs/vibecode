"""Claude dispatch permissions use the selected account, a reviewed plan and a closed family list."""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / 'skills/setup/scripts/claude_rules_setup.py'
DOCTOR = ROOT / 'skills/setup/scripts/checkup.py'
WRAPPER = (ROOT / 'skills/delegate/scripts/delegate_env.py').resolve()
OTHER = 'Bash(synthetic-tool --quiet)'


class ClaudeRulesSetupTest(unittest.TestCase):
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

    def record(self, state):
        self.host.write_text('\n'.join([*self.config, '', '## Sandbox', f'- Shared sandbox: {state}',
                                       '- srt: /synthetic/bin/srt, version 0.0.83', '']))

    def invoke(self, *args):
        return subprocess.run([sys.executable, '-I', str(SETUP), *args], cwd=self.home,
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
        start = f"Bash(python3 -I {WRAPPER} --family {family} --dispatch-id * "
        return [start + cap + "-- " + child + " *)" for cap in ("", "--hard-cap-minutes * ")]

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
        self.assertEqual(evidence['reason'],
                         '0 current, 0 stale. No current rule for antigravity, codex. Run /setup delegation.')
        _, digest = self.preview('preview', '--family', 'codex', '--family', 'antigravity')
        self.apply(digest)
        evidence = row()
        self.assertEqual(evidence['status'], 'ok')
        self.assertEqual(evidence['reason'], '4 current, 0 stale')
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


if __name__ == '__main__':
    unittest.main()
