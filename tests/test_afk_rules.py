"""afk's generated rule table and the size of its procedure (docs/specs/afk-autonomy.md E, acceptance 8)."""
import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_afk import ROOT, AfkBase

RULES = ROOT / 'skills/afk/references/rules.md'
LIMIT = 8704  # 8.5 KB: SKILL.md plus references/lease-rules.md


class RuleTableTest(AfkBase):
    def rules(self):
        afk = self.load()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(afk, 'private_folder', side_effect=AssertionError):
            self.assertEqual(afk.main(['rules']), 0)  # reads no setup, lease or state
        return out.getvalue(), afk

    def test_the_reference_equals_the_generated_table(self):
        output, _ = self.rules()
        self.assertEqual(RULES.read_text(), output, 'run: python3 -I skills/delegate/scripts/afk.py rules > ' + str(RULES.relative_to(ROOT)))

    def test_the_table_is_built_from_the_data_check_reads(self):
        output, afk = self.rules()
        for name in (*afk.CREDENTIAL_COMMANDS, *afk.FLOOR_NAMES, *afk.ENV_EXCEPTIONS, *afk.DEFAULT_NAMES,
                     *afk.RETIRED, *afk.KINDS, *afk.PROJECT_KEYS):
            with self.subTest(name=name):
                self.assertIn(f'`{name}`', output)
        for row in afk.__doc__.split('| Rule | Enforcer |')[1].split('\n\n')[0].splitlines()[2:]:
            self.assertIn(row, output)

    def test_github_selectors_outside_the_checkout_are_not_covered(self):
        self.start('## afk\n- Default branch: open\n')
        for args in (
                ['repo', 'delete', '--yes', 'other/x'],
                ['repo', 'archive', '-y', 'other/x'],
                ['api', 'graphql'],
                ['api', '-X', 'POST', '/orgs/other/repos'],
                ['variable', 'set', 'A', '--org=other'],
                ['variable', 'set', 'A', '-o', 'other'],
                ['variable', 'set', 'A', '-oother'],
                ['variable', 'set', 'A', '-o=other'],
                ['ruleset', 'list', '-o', 'other']):
            with self.subTest(args=args):
                self.check(argv=['gh', *args], tier=3, code='not-covered')
        self.check(argv=['gh', 'repo', 'archive', '-y', 'example/demo'])

    def test_github_secret_reaches_the_floor_before_organization_coverage(self):
        self.start('## afk\n- Default branch: open\n')
        self.check(argv=['gh', 'secret', 'set', 'A'], tier=3, code='floor')
        for flag in ('--org', '-o'):
            with self.subTest(flag=flag):
                self.check(argv=['gh', 'secret', 'set', 'A', flag, 'other'], tier=3, code='floor')

    def test_the_procedure_stays_within_its_size(self):
        size = sum(len((ROOT / 'skills/afk' / name).read_bytes()) for name in ('SKILL.md', 'references/lease-rules.md'))
        self.assertLessEqual(size, LIMIT)

    def test_the_procedure_points_to_the_table(self):
        for name in ('SKILL.md', 'references/lease-rules.md', 'references/decide.md', 'references/merge-gate.md'):
            with self.subTest(name=name):
                self.assertIn('rules.md', (ROOT / 'skills/afk' / name).read_text())
        setup = (ROOT / 'skills/setup/references/features/afk.md').read_text()
        self.assertIn('afk.py rules', setup)
        # One mode since 0.3.3 (docs/specs/afk-one-mode.md): no mode or limit question, and no such flag.
        for word in ('Strict', '--mode', '--max-runs', '--merge', 'How much may the agents do'):
            self.assertNotIn(word, setup)


if __name__ == '__main__':
    unittest.main()
