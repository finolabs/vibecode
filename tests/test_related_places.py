import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/related_places.py'


class RelatedPlacesTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.env = {
            'PATH': os.defpath,
            'HOME': str(self.root),
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_AUTHOR_NAME': 'Test',
            'GIT_COMMITTER_NAME': 'Test',
            'GIT_AUTHOR_EMAIL': 'synthetic@example.com',
            'GIT_COMMITTER_EMAIL': 'synthetic@example.com',
        }
        self.git('init', '-q')
        for path, content in {
            'README.md': 'Title\napply the rule\n',
            'docs/specs/example.md': 'apply the rule\n',
            'rules/AGENTS.md': 'apply the rule\n',
            'CLAUDE.md': 'apply the rule\n',
            'skills/check/SKILL.md': 'apply the rule\n',
            'skills/other/SKILL.md': 'Use the `check` skill.\n',
            'skills/other/references/detail.md': 'See `/check` first.\n',
            'skills/other/references/namespaced-command.md': 'Use `/finolabs-vibecode:check host <task>`.\n',
            'skills/other/references/namespaced-name.md': 'Use `finolabs-vibecode:check`.\n',
            'skills/other/references/command-arguments.md': 'Use `/check compaction`.\n',
            'skills/other/references/span-arguments.md': 'Use `check compaction`.\n',
            'skills/other/references/upgrades.json': '{"setup": "/check compaction"}\n',
            'skills/other/references/plain.md': 'Run a check before making changes.\n',
            'scripts/touched.py': '# apply the rule\n',
            'scripts/shared.py': '# apply the rule\n',
            'skills/other/scripts/shared.py': '# apply the rule\n',
        }.items():
            self.write(path, content)
        self.commit('Base')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.write('scripts/touched.py', '# now apply the rule\n')
        self.write('skills/check/SKILL.md', 'Use this to apply the rule.\n')
        self.commit('Change')

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.root, env=self.env, capture_output=True,
                              text=True, check=True).stdout

    def commit(self, subject):
        self.git('add', '.')
        self.git('commit', '-qm', subject)

    def run_report(self, words, base=None):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), '--base', base or self.base, '--words', words],
                              cwd=self.root, env=self.env, capture_output=True, text=True)

    def test_words_list_sorted_untouched_files_and_fold_identical_copies(self):
        result = self.run_report(r'apply the r.le')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(result.stdout.index('README.md: 2'), result.stdout.index('docs/specs/example.md: 1'))
        self.assertIn('scripts/shared.py: 1 (identical copies: skills/other/scripts/shared.py)', result.stdout)
        self.assertFalse(any(line.startswith('skills/other/scripts/shared.py:') for line in result.stdout.splitlines()))
        self.assertNotIn('scripts/touched.py', result.stdout)

    def test_host_files_show_matches_and_change_status(self):
        result = self.run_report('apply the rule')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('CLAUDE.md: untouched (lines 1)', result.stdout)
        self.assertIn('rules/AGENTS.md: untouched (lines 1)', result.stdout)
        self.assertIn('skills/check/SKILL.md: changed (lines 1)', result.stdout)
        self.assertIn('skills/other/SKILL.md: untouched', result.stdout)

    def test_untouched_skill_references_name_files_even_without_word_matches(self):
        result = self.run_report('unmatched')
        self.assertEqual(result.returncode, 0, result.stderr)
        for path in ('skills/other/SKILL.md', 'skills/other/references/detail.md'):
            self.assertIn(f'{path}: references check', result.stdout)

    def test_untouched_skill_references_recognize_commands_and_namespaced_names(self):
        result = self.run_report('unmatched')
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ('namespaced-command.md', 'namespaced-name.md', 'command-arguments.md',
                     'span-arguments.md', 'upgrades.json'):
            with self.subTest(name=name):
                self.assertIn(f'skills/other/references/{name}: references check', result.stdout)
        self.assertNotIn('skills/other/references/plain.md: references check', result.stdout)

    def test_bad_regex_is_a_usage_error(self):
        result = self.run_report('[')
        self.assertEqual(result.returncode, 2)
        self.assertIn('invalid regex', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_missing_base_reports_unavailable_with_failure_exit(self):
        result = self.run_report('apply the rule', base='no-such-ref')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, 'related_places: could not read the Git comparison\n')

    def test_broad_regex_caps_matches_and_keeps_host_files(self):
        for index in range(200):
            self.write(f'docs/example-{index:03}.md', 'apply the rule\n' * 20)
        self.commit('Add references')
        # The broad matches must be in the base to be listed as untouched.
        self.write('scripts/new.py', '# unrelated\n')
        self.commit('Make a change')
        result = self.run_report('apply the rule', base='HEAD^')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('docs/example-000.md: 1, 2, 3, 4, 5, 6, 7, 8', result.stdout)
        self.assertNotIn('docs/example-199.md', result.stdout)
        self.assertIn('144 more places omitted (60-row limit). Try a narrower --words pattern.', result.stdout)
        self.assertIn('rules/AGENTS.md: untouched (lines 1)', result.stdout)
