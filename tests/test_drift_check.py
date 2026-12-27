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
    'docs/how-it-compares.md', 'docs/diagrams/example.html',
    'skills/help/references/map.md', 'skills/help/references/tips.md',
    'skills/help/references/troubleshooting.md', 'skills/setup/references/check.md',
    'skills/update/references/upgrades.json', 'skills/delegate/references/host-template.md',
    'skills/setup/references/instructions/contract-template.md',
    'skills/setup/references/instructions/work-tracking-block.md',
}
SAMPLE_HELP = 'skills/help/references/skills/sample.md'
HOST_TEMPLATE = 'skills/delegate/references/host-template.md'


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
        self.write('docs/diagrams/example-light.html', '<p>Light example</p>\n')
        self.write('docs/diagrams/example-dark.html', '<p>Dark example</p>\n')
        self.write('docs/diagrams/archive/skip.html', '<p>Archive</p>\n')
        self.write('skills/sample/SKILL.md', 'Original skill\n')
        self.write('skills/other/SKILL.md', 'Use `/sample`.\n')
        self.write('skills/other/references/reference.md', 'Use `/sample feature`.\n')
        self.write(SAMPLE_HELP, 'Sample help\n')
        self.write('skills/help/references/skills/other.md', 'Other help\n')
        self.commit('Base')
        self.git('tag', 'v1.2.3')
        self.git('checkout', '-qb', 'unit-one')
        self.write('skills/sample/SKILL.md', 'Updated skill\n')
        self.write('docs/diagrams/example-dark.html', '<p>Updated dark example</p>\n')
        self.write('CLAUDE.md', '# Adjust rules\n\n## Agent skills\n\nUse this block.\n')
        self.commit('Update the skill')
        self.merge('unit-one', 10)
        self.git('checkout', '-qb', 'unit-two')
        self.write('README.md', 'Updated\n')
        self.write('CLAUDE.md', '# Adjust rules\n\n## Agent skills\n\nNew block.\n')
        self.commit('Update the docs')
        self.merge('unit-two', 11)
        self.rows = {place: 'checked: still matches' for place in FIXED | {SAMPLE_HELP}}
        self.rows['README.md'] = 'changed in #11'
        self.rows['CLAUDE.md: ## Agent skills'] = 'changed in #11'
        self.rows['docs/diagrams/example.html'] = 'changed in #10'
        self.rows['PRIVACY.md'] = 'deferred by the owner: follow up next version'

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

    def table(self):
        return '| Place | Result |\n| --- | --- |\n' + ''.join(
            f'| `{place}` | {result} |\n' for place, result in sorted(self.rows.items())
        )

    def record(self, tail=''):
        self.write(RECORD, '# Release\n\n## Drift review\n\n' + self.table() + tail)

    def run_check(self, *args):
        return self.command(sys.executable, '-I', str(SCRIPT), '--base', 'v1.2.3', '--record', RECORD, *args)

    def assert_missing(self, outcome, *places):
        self.assertEqual((outcome.returncode, outcome.stderr), (1, ''))
        lines = outcome.stdout.splitlines()
        self.assertEqual(len(lines), len(places), outcome.stdout)
        for line, place in zip(lines, sorted(places)):
            self.assertRegex(line, r'^missing #[1-9][0-9]* ' + re.escape(place) + '$')

    def test_squash_merge_supplies_its_pull_request_number(self):
        self.write('README.md', 'Squashed update\n')
        self.commit('Update the setup instructions (#12)')
        self.rows['README.md'] = 'changed in #12'
        self.record()
        outcome = self.run_check()
        self.assertEqual((outcome.returncode, outcome.stdout, outcome.stderr), (0, 'drift ok (3, 15)\n', ''))

    def test_complete_record_then_removed_row(self):
        self.record()
        status = self.git('status', '--porcelain')
        outcome = self.run_check()
        self.assertEqual((outcome.returncode, outcome.stdout, outcome.stderr), (0, 'drift ok (2, 15)\n', ''))
        self.assertEqual(self.git('status', '--porcelain'), status)
        del self.rows[HOST_TEMPLATE]
        self.record()
        self.assert_missing(self.run_check(), HOST_TEMPLATE)

    def test_requires_only_changed_skill_help_and_one_place_per_diagram(self):
        del self.rows[SAMPLE_HELP]
        del self.rows['docs/diagrams/example.html']
        self.record()
        self.assert_missing(self.run_check(), SAMPLE_HELP, 'docs/diagrams/example.html')

    def test_rejects_dashes_empty_reasons_and_unrelated_changes(self):
        self.rows['docs/how-it-compares.md'] = '—'
        self.rows['PRIVACY.md'] = 'checked:   '
        self.rows['README.md'] = 'changed in #10'
        self.rows['CLAUDE.md: ## Agent skills'] = 'changed in #10'
        self.rows['docs/diagrams/example.html'] = 'changed in #12'
        self.record()
        self.assert_missing(self.run_check(), 'docs/how-it-compares.md', 'PRIVACY.md', 'README.md',
                            'CLAUDE.md: ## Agent skills', 'docs/diagrams/example.html')

    def test_reports_legacy_dashes_once_per_place(self):
        table = '| Surface | Result |\n| --- | --- |\n| Help map | — |\n'
        self.write(RECORD, f'# Release\n\n## Drift review\n\n### #10\n\n{table}\n### #11\n\n{table}')
        self.assert_missing(self.run_check(), *FIXED, SAMPLE_HELP, 'Help map')

    def test_ignores_tables_outside_the_section_and_in_fences(self):
        example = self.table()
        del self.rows['README.md']
        self.record('\n```markdown\n' + example + '```\n\n## Other\n\n' + example)
        self.assert_missing(self.run_check(), 'README.md')

    def test_duplicate_rows_do_not_cover_a_place(self):
        self.record('| docs/diagrams/example-light.html | checked: repeated |\n')
        self.assert_missing(self.run_check(), 'docs/diagrams/example.html')

    def test_two_tables_do_not_cover_a_version(self):
        readme = self.rows.pop('README.md')
        tail = f'\n| Place | Result |\n| --- | --- |\n| README.md | {readme} |\n'
        self.record(tail)
        self.assert_missing(self.run_check(), *FIXED, SAMPLE_HELP)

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
        self.assertEqual((outcome.returncode, outcome.stdout), (0, 'drift ok (2, 15)\n'), outcome.stderr)

    def test_release_merge_matches_release_head_before_tagging(self):
        self.record()
        release = self.run_check('--head', 'dev/v1.2.4')
        self.assertEqual((release.returncode, release.stdout), (0, 'drift ok (2, 15)\n'))
        self.git('checkout', '-qb', 'main', 'v1.2.3')
        self.git('merge', '-q', '--no-ff', '-m',
                 'Merge pull request #12 from example/dev/v1.2.4', 'dev/v1.2.4')
        merged = self.run_check()
        self.assertEqual((merged.returncode, merged.stdout, merged.stderr),
                         (release.returncode, release.stdout, release.stderr))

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
            ('pull_request', 'main', 'dev/v1.2.4/topic', 'false'),
            ('pull_request', 'main', 'dev/v1.2', 'false'),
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
        del self.rows['README.md']
        self.record()
        result = self.command('bash', '-e', '-c', step.split('run: |\n', 1)[1], env={
            **self.env, 'HEAD_REF': 'dev/v1.2.4', 'RELEASE_HEAD': release_head,
        })
        self.assert_missing(result, 'README.md')
