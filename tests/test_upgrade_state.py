"""Read-only upgrade-note checks over synthetic host configs; nothing is written or run."""

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'skills/setup/scripts'))
spec = importlib.util.spec_from_file_location('upgrade_state', ROOT / 'skills/setup/scripts/upgrade_state.py')
us = importlib.util.module_from_spec(spec)
spec.loader.exec_module(us)


class UpgradeStateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = account(self, self.base / 'home')
        self.host = self.home / '.finolabs/vibecode/host.md'
        self.host.parent.mkdir(parents=True)

    def state(self, name, text=None):
        if text is not None:
            self.host.write_text(text)
        before = self.host.read_bytes() if self.host.exists() else None
        code = us.main([name])
        self.assertEqual(self.host.read_bytes() if self.host.exists() else None, before)
        return code

    def test_legacy_sections_and_lines_are_open_until_deleted(self):
        cases = {'no-checks-section': '## Checks\n- repo: x\n',
                 'no-project-settings': '## Project settings\n- repo: parallel=4\n',
                 'no-project-labels': '## Project labels\n- repo: Demo\n',
                 'no-global-lines': '## Project progress\n- Project progress: on\n- Ledger project: demo\n',
                 'no-parallel-lines': '## Limits\n- Parallel dispatches: at most 6 at one time.\n'}
        for name, text in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self.state(name, '## Routing\non\n' + text), us.OPEN)
                self.assertEqual(self.state(name, '## Routing\non\n## Limits\n- Machine role: laptop\n'), us.DONE)
        # A fenced example is not a section, and Task file: alone counts as a global line.
        self.assertEqual(self.state('no-checks-section', '```\n## Checks\n```\n'), us.DONE)
        self.assertEqual(self.state('no-global-lines', 'Task file: tasks.md\n'), us.OPEN)

    def test_missing_host_config_has_nothing_left_over(self):
        self.assertFalse(self.host.exists())
        self.assertEqual(self.state('no-checks-section'), us.DONE)
        self.assertEqual(self.state('matrix'), us.NOT_APPLICABLE)
        self.assertEqual(self.state('levels'), us.OPEN)

    def test_matrix_levels_and_afk(self):
        self.assertEqual(self.state('matrix', '## Agent roles\n- code review: codex\n'), us.OPEN)
        self.assertEqual(self.state('matrix', '## Assignment matrix\n## Agent levels\n'), us.OPEN)
        self.assertEqual(self.state('matrix', '## Assignment matrix\n- Judge: host\n'), us.DONE)
        self.assertEqual(self.state('matrix', '## Routing\non\n'), us.NOT_APPLICABLE)
        # Since 0.3.1 a legacy Agent levels section is not read, so it no longer records levels.
        self.assertEqual(self.state('levels', '## Agent levels\n'), us.OPEN)
        self.assertEqual(self.state('levels', '## Assignment matrix\n'), us.DONE)
        self.assertEqual(self.state('levels', '## Routing\n'), us.OPEN)
        self.assertEqual(self.state('afk', '## afk\n- Merge: no\n'), us.DONE)
        self.assertEqual(self.state('afk', '## Routing\n'), us.OPEN)
        self.assertEqual(self.state('afk-decisions', '## afk\n- Merge: no\n'), us.OPEN)
        self.assertEqual(self.state('afk-decisions', '## afk\n- Excerpts leave the machine: no\n'), us.DONE)
        self.assertEqual(self.state('afk-decisions', '## Routing\n- Excerpts leave the machine: no\n'), us.OPEN)
        # The old heading is no longer read, so it satisfies neither state.
        self.assertEqual(self.state('afk', '## Autopilot\n- Merge: no\n'), us.OPEN)
        self.assertEqual(self.state('afk-decisions', '## Autopilot\n- Excerpts leave the machine: no\n'), us.OPEN)

    def test_settings_file_step_tracks_conversion_even_when_one_file_is_lost(self):
        from settings_writer import transact

        self.assertEqual(self.state('settings-file'), us.NOT_APPLICABLE)
        self.assertEqual(self.state('settings-file', '# Personal instructions\n'), us.NOT_APPLICABLE)
        self.host.write_bytes(b'\xff')
        self.assertEqual(self.state('settings-file'), us.UNKNOWN)
        self.assertEqual(self.state('settings-file', '## Routing\non\n'), us.OPEN)
        preview = transact('convert')
        transact('convert', token=preview.token)
        self.assertEqual(self.state('settings-file'), us.DONE)
        marker = self.host.read_bytes()
        self.host.unlink()
        self.assertEqual(self.state('settings-file'), us.DONE)
        self.host.write_bytes(marker)
        (self.host.parent / 'settings.json').unlink()
        self.assertEqual(self.state('settings-file'), us.DONE)

    def test_settings_file_step_walks_a_030_host_with_the_review_and_light_limits(self):
        from settings_writer import transact

        old = ('## Reviews\n- Rework limit: 3\n- Review test modules: 6\n- PR size limit: 2000\n\n'
               '## Heavy jobs\n- Light slots: 4\n- Light load: 12\n- Unit test memory minimum GB: 0.75\n'
               '- Unit test memory ceiling GB: 3\n')
        self.assertEqual(self.state('settings-file', old), us.OPEN)
        preview = transact('convert')
        transact('convert', token=preview.token)
        self.assertEqual(self.state('settings-file'), us.DONE)
        import settings
        snap = settings.load(canonical_only=True)
        self.assertEqual(snap.data['reviews'], {'rework_limit': 3, 'review_test_modules': 6, 'pr_size_limit': 2000})
        self.assertEqual(snap.data['heavy_jobs']['limits'], {'light_slots': 4, 'light_load': 12.0,
                                                             'unit_test_memory_gb': 0.75, 'unit_test_ceiling_gb': 3.0})
        self.assertEqual(settings.review_test_modules(snap), 6)
        self.assertEqual(settings.heavy_limits(snap)[0]['light_slots'], 4)
        # A moved section written back by hand leaves the step open until it is gone.
        converted = self.host.read_text()
        self.assertEqual(self.state('settings-file', converted + '\n## Heavy jobs\n- Light slots: 2\n'), us.OPEN)
        self.assertEqual(self.state('settings-file', converted), us.DONE)

    def test_roles_retired_is_done_without_agent_roles_or_with_a_valid_matrix(self):
        matrix = '## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n- codex: levels 1-5; roles code-review\n'
        self.assertEqual(self.state('roles-retired'), us.DONE)
        self.assertEqual(self.state('roles-retired', '## Routing\non\n'), us.DONE)
        self.assertEqual(self.state('roles-retired', '## Agent roles\n- judge: jev\n'), us.OPEN)
        self.assertEqual(self.state('roles-retired', '## Agent roles\n- judge: jev\n' + matrix), us.DONE)
        # A matrix that is invalid or lacks its own consent does not hold the roles yet.
        self.assertEqual(self.state('roles-retired', '## Agent roles\n- judge: jev\n'
                                    + matrix.replace('yes (2026-11-09)', 'no')), us.OPEN)
        self.assertEqual(self.state('roles-retired', '```\n## Agent roles\n```\n'), us.DONE)

    def test_levels_retired_is_done_without_agent_levels_or_with_a_valid_matrix(self):
        matrix = '## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n- codex: levels 1-5\n'
        levels = '## Agent levels\n- Consent: yes (2026-10-01)\n- codex: levels 1-4\n'
        self.assertEqual(self.state('levels-retired'), us.DONE)
        self.assertEqual(self.state('levels-retired', '## Routing\non\n'), us.DONE)
        self.assertEqual(self.state('levels-retired', levels), us.OPEN)
        self.assertEqual(self.state('levels-retired', levels + matrix), us.DONE)
        self.assertEqual(self.state('levels-retired', levels + matrix.replace('yes (2026-11-09)', 'no')), us.OPEN)
        self.assertEqual(self.state('levels-retired', '```\n## Agent levels\n```\n'), us.DONE)

    def test_afk_section_is_open_until_the_old_heading_is_gone(self):
        self.assertEqual(self.state('afk-section', '## Autopilot\n- Merge: no\n'), us.OPEN)
        self.assertEqual(self.state('afk-section', '## Autopilot\n- Merge: no\n\n## afk\n- Merge: no\n'), us.OPEN)
        self.assertEqual(self.state('afk-section', '## Routing\non\n## afk\n- Merge: no\n'), us.DONE)
        # Never set up: nothing to move. A fenced example is not a section.
        self.assertEqual(self.state('afk-section', '## Routing\non\n'), us.NOT_APPLICABLE)
        self.assertEqual(self.state('afk-section', '## afk\n- Merge: no\n```\n## Autopilot\n```\n'), us.DONE)

    def test_afk_upgrade_steps_keep_their_answers_in_settings_state(self):
        import settings

        self.host.write_text('## afk\n- Excerpts leave the machine: no\n')
        steps = ('afk', 'afk-decisions', 'afk-section')
        legacy = tuple(self.state(step) for step in steps)
        self.assertEqual(legacy, (us.DONE,) * 3)
        stored, text = settings.build_conversion(self.host.read_bytes(), settings.datetime.date(2026, 12, 8))
        self.host.write_bytes(text)
        path = self.host.parent / 'settings.json'
        path.write_bytes(stored)
        path.chmod(0o600)
        with mock.patch.object(settings, '_TEST_JSON_PATH', True):
            self.assertEqual(tuple(self.state(step) for step in steps), legacy)

    def test_several_states_combine(self):
        self.host.write_text('## Project settings\n')
        self.assertEqual(us.main(['no-project-settings', 'no-global-lines']), us.OPEN)
        self.host.write_text('Task file: x\n')
        self.assertEqual(us.main(['no-project-settings', 'no-global-lines']), us.OPEN)
        self.host.write_text('## Routing\n')
        self.assertEqual(us.main(['no-project-settings', 'no-global-lines']), us.DONE)
        self.assertEqual(us.main(['matrix', 'no-checks-section']), us.DONE)
        self.assertEqual(us.main(['matrix', 'matrix']), us.NOT_APPLICABLE)
        self.assertEqual(us.main(['matrix', 'other']), us.UNKNOWN)

    def test_unknown_input_and_unreadable_config_are_unknown(self):
        for argv in ([], ['other'], ['matrix', 'x'], ['matrix'] * 9):
            with self.subTest(argv=argv):
                self.assertEqual(us.main(argv), us.UNKNOWN)
        self.host.write_bytes(b'\xff\xfe')
        self.assertEqual(us.main(['no-checks-section']), us.UNKNOWN)
        with mock.patch.object(us.dr, 'consent_root', return_value=None):
            self.assertEqual(us.main(['matrix']), us.UNKNOWN)

    def test_legacy_names_are_fixed_strings(self):
        text = ('## Checks\n## Project settings\n## Project labels\n- Ledger project: secret-name\n'
                '## Limits\n- Parallel per family: claude=2\n')
        self.assertEqual(us.legacy(text), ['## Checks', '## Project settings', '## Project labels',
                                           'Ledger project:/Task file: lines', 'Parallel lines in ## Limits'])
        self.assertEqual(us.legacy('## Limits\n- Machine role: laptop\n'), [])

    def test_repository_checks_follow_the_approved_list_of_the_current_repository(self):
        outside = self.base / 'plain'
        outside.mkdir()
        with mock.patch.object(os, 'getcwd', return_value=str(outside)):
            self.assertEqual(us.main(['repo-checks']), us.NOT_APPLICABLE)
        repo = self.base / 'repo'
        (repo / '.git').mkdir(parents=True)
        import checks_list
        with mock.patch.object(os, 'getcwd', return_value=str(repo)):
            with mock.patch.object(checks_list, 'checks_for', return_value=([], 'no entry')):
                self.assertEqual(us.main(['repo-checks']), us.OPEN)
            with mock.patch.object(checks_list, 'checks_for', return_value=([('test', ['make', 'test'])], None)):
                self.assertEqual(us.main(['repo-checks']), us.DONE)


if __name__ == '__main__':
    unittest.main()
