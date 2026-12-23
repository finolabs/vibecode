import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/drift_check.py'
RECORD = 'docs/specs/release-1.2.4.md'
WORKFLOW = ROOT / '.github/workflows/validate.yml'
FIXED = {
    'README.md', 'CLAUDE.md: ## Agent skills', 'rules/AGENTS.md', 'PRIVACY.md',
    'docs/how-it-compares.md', 'docs/diagrams/example-dark.html',
    'skills/help/references/map.md', 'skills/help/references/tips.md',
    'skills/help/references/troubleshooting.md', 'skills/setup/references/check.md',
    'skills/update/references/upgrades.json', 'skills/delegate/references/host-template.md',
    'skills/setup/references/instructions/contract-template.md',
    'skills/setup/references/instructions/work-tracking-block.md',
}
DERIVED = {
    'skills/help/references/skills/sample.md', 'skills/other/SKILL.md',
    'skills/other/references/reference.md', 'docs/a/setting.md', 'docs/b/setting.md',
    'docs/runner.md',
}


class DriftCheckTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.env = {
            'PATH': str(Path(sys.executable).parent) + os.pathsep + os.defpath,
            'HOME': str(self.root),
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_AUTHOR_NAME': 'Test',
            'GIT_COMMITTER_NAME': 'Test',
            'GIT_AUTHOR_EMAIL': 'synthetic@example.com',
            'GIT_COMMITTER_EMAIL': 'synthetic@example.com',
        }
        self.git('init', '-qb', 'dev/v1.2.4')
        self.write('README.md', 'Original\n')
        self.write('CLAUDE.md', '# Rules\n\n## Agent skills\n\nUse this block.\n')
        self.write('docs/diagrams/example-dark.html', '<p>Example</p>\n')
        self.write('docs/diagrams/archive/skip.html', '<p>Archive</p>\n')
        self.write('skills/sample/SKILL.md', 'Original skill\n')
        self.write('skills/other/SKILL.md', 'Use `/sample`.\n')
        self.write('skills/other/references/reference.md', 'Use `/sample feature`.\n')
        self.write('docs/a/setting.md', 'Use `refresh_window`.\n')
        self.write('docs/b/setting.md', 'Use `refresh_window`.\n')
        self.write('docs/runner.md', 'Run `new_runner.py`.\n')
        self.commit('Base')
        self.git('tag', 'v1.2.3')
        self.git('checkout', '-qb', 'unit-one')
        self.write('skills/sample/SKILL.md', 'Updated skill\n')
        self.write('skills/sample/scripts/new_runner.py', 'window = settings.get("refresh_window")\n')
        self.write('CLAUDE.md', '# Adjust rules\n\n## Agent skills\n\nUse this block.\n')
        self.commit('Update the skill')
        self.merge('unit-one', 10)
        self.git('checkout', '-qb', 'unit-two')
        self.write('README.md', 'Updated\n')
        self.write('CLAUDE.md', '# Adjust rules\n\n## Agent skills\n\nNew block.\n')
        self.commit('Update the docs')
        self.merge('unit-two', 11)
        self.rows = {
            10: {place: 'checked: still matches' for place in FIXED | DERIVED},
            11: {place: 'checked: still matches' for place in (FIXED | {'skills/sample/SKILL.md', 'skills/other/SKILL.md'})
                 - {'README.md', 'CLAUDE.md: ## Agent skills'}},
        }
        self.rows[10]['README.md'] = 'changed in #11'
        self.rows[10]['CLAUDE.md: ## Agent skills'] = 'changed in #11'
        self.rows[10]['docs/diagrams/example-dark.html'] = 'deferred by the owner: follow up next version'

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def command(self, *args, env=None):
        return subprocess.run(args, cwd=self.root, env=self.env if env is None else env,
                              capture_output=True, text=True, timeout=30)

    def git(self, *args):
        result = self.command('git', *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-qm', message)

    def merge(self, branch, number):
        self.git('checkout', '-q', 'dev/v1.2.4')
        self.git('merge', '-q', '--no-ff', '-m', f'Merge pull request #{number} from example/{branch}', branch)

    def record(self, tail=''):
        text = '# Release\n\n## Drift review\n'
        for number, rows in self.rows.items():
            text += f'\n### #{number}\n\n| Place | Result |\n| --- | --- |\n'
            for place, result in sorted(rows.items()):
                text += f'| `{place}` | {result} |\n'
        self.write(RECORD, text + tail)

    def run_check(self, *args):
        return self.command(sys.executable, str(SCRIPT), '--base', 'v1.2.3', '--record', RECORD, *args)

    def test_complete_record_then_removed_row(self):
        self.record()
        status = self.git('status', '--porcelain')
        outcome = self.run_check()
        self.assertEqual((outcome.returncode, outcome.stdout, outcome.stderr), (0, 'drift ok (2, 34)\n', ''))
        self.assertEqual(self.git('status', '--porcelain'), status)
        del self.rows[10]['skills/delegate/references/host-template.md']
        self.record()
        outcome = self.run_check()
        self.assertEqual((outcome.returncode, outcome.stdout),
                         (1, 'missing #10 skills/delegate/references/host-template.md\n'))

    def test_requires_each_derived_place_for_the_pr_that_touched_its_subject(self):
        for place in DERIVED:
            del self.rows[10][place]
        self.record()
        outcome = self.run_check()
        self.assertEqual(outcome.returncode, 1)
        self.assertEqual(outcome.stdout.splitlines(), [f'missing #10 {place}' for place in sorted(DERIVED)])

    def test_reports_dashes_invalid_reasons_and_unrelated_later_changes(self):
        self.rows[10]['docs/a/setting.md'] = '—'
        self.rows[10]['docs/b/setting.md'] = 'checked:   '
        self.rows[10]['docs/runner.md'] = 'changed in #11'
        self.rows[11]['PRIVACY.md'] = 'changed in #10'
        self.record()
        outcome = self.run_check()
        self.assertEqual(outcome.returncode, 1)
        self.assertEqual(outcome.stdout.splitlines(), [
            'missing #10 docs/a/setting.md', 'missing #10 docs/b/setting.md',
            'missing #10 docs/runner.md', 'missing #11 PRIVACY.md',
        ])

    def test_ignores_tables_outside_the_section_and_in_fences(self):
        del self.rows[10]['README.md']
        table = '### #10\n\n| Place | Result |\n| --- | --- |\n| README.md | checked: matches |\n'
        self.record('\n```markdown\n' + table + '```\n\n## Other\n\n' + table)
        outcome = self.run_check()
        self.assertEqual((outcome.returncode, outcome.stdout), (1, 'missing #10 README.md\n'))

    def test_duplicate_rows_do_not_cover_a_place(self):
        self.record('| PRIVACY.md | checked: repeated |\n')
        outcome = self.run_check()
        self.assertEqual((outcome.returncode, outcome.stdout), (1, 'missing #11 PRIVACY.md\n'))

    def test_nonexistent_base_fails(self):
        self.record()
        outcome = self.run_check('--base', 'v0.0.0')
        self.assertEqual(outcome.returncode, 1)
        self.assertIn('could not read the Git comparison', outcome.stderr)

    def test_follows_release_branch_when_published_tag_is_on_main(self):
        self.record()
        self.git('checkout', '-qb', 'main', 'v1.2.3')
        self.git('merge', '-q', '--no-ff', '-m',
                 'Merge pull request #12 from example/dev/v1.2.4', 'dev/v1.2.4')
        self.git('tag', 'v1.2.4')
        outcome = self.run_check('--head', 'v1.2.4')
        self.assertEqual((outcome.returncode, outcome.stdout), (0, 'drift ok (2, 34)\n'), outcome.stderr)

    def test_workflow_identifies_release_pr_and_propagates_failure(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        classify = re.search(r'id: release-base\n.*?run: \|\n((?: {10}[^\n]*\n)+)', workflow, re.S)[1]
        step = re.search(r'name: Release drift review\n(.*?)(?=^      - )', workflow, re.S | re.M)[1]
        self.assertIn("if: steps.release-base.outputs.release_pr == 'true'", step)
        self.assertIn('RELEASE_HEAD: ${{ github.event.pull_request.head.sha }}', step)
        self.assertIn('[[ "$CHECKS" == success', workflow)
        for event, base, branch, expected in [
            ('pull_request', 'main', 'dev/v1.2.4', 'true'),
            ('pull_request', 'main', 'feature', 'false'),
            ('pull_request', 'main', 'dev/vnext', 'false'),
            ('pull_request', 'dev/v1.2.4', 'dev/v1.2.5', 'false'),
            ('push', 'main', 'dev/v1.2.4', 'false'),
        ]:
            with self.subTest(event=event, base=base, branch=branch):
                output = self.root / 'workflow-output'
                self.write(output.name, '')
                result = self.command('bash', '-e', '-c', classify, env={
                    **self.env, 'EVENT_NAME': event, 'BASE_REF': base, 'HEAD_REF': branch,
                    'GITHUB_OUTPUT': str(output),
                })
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'release_pr={expected}', output.read_text().splitlines())
        # The checkout may be GitHub's test merge, with the release tip as its second parent.
        release_head = self.git('rev-parse', 'HEAD').strip()
        self.git('checkout', '-qb', 'main', 'v1.2.3')
        self.git('merge', '-q', '--no-ff', '-m', 'Test merge', 'dev/v1.2.4')
        (self.root / 'scripts').symlink_to(SCRIPT.parent, target_is_directory=True)
        del self.rows[10]['README.md']
        self.record()
        result = self.command('bash', '-e', '-c', step.split('run: |\n', 1)[1], env={
            **self.env, 'HEAD_REF': 'dev/v1.2.4', 'RELEASE_HEAD': release_head,
        })
        self.assertEqual((result.returncode, result.stdout), (1, 'missing #10 README.md\n'), result.stderr)
