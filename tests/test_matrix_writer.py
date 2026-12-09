"""The decision matrix writer of `matrix_setup.py` (docs/specs/decision-matrix.md parts I, J2, J4, L item 4).

Synthetic accounts and install names only. Covers the preview token, the setup lock, backups, product-rule refusals,
the one-time ceiling warning, thin rows, conversion, rollback, the compatibility checks and fault injection."""
import contextlib
from datetime import date
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account
from tests.decision_matrix_fixture import host, machine, reach

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/setup/scripts/matrix_setup.py'
TODAY = '2026-12-09'
BARE = machine() + reach()
LEGACY = host(['claude: levels 1-5', 'codex: levels 1-5; model gpt-6.2-sol; roles code-review'])


def C(install, model, effort):
    return {'install': install, 'model': model, 'effort': effort}


DOCS = {'rows': {'review.docs': {'1-5': [C('codex', 'gpt-6.2-sol', 'medium'), C('claude', 'claude-opus-5-5', 'medium')]}}}
DOCS_ALT = {'rows': {'review.docs': {'1-5': [C('claude', 'claude-opus-5-5', 'medium'), C('codex', 'gpt-6.2-sol', 'medium')]}}}


def load():
    spec = importlib.util.spec_from_file_location('matrix_setup_writer_test', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.today = lambda: TODAY
    return module


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.home = account(self, base / 'home')
        patch = mock.patch.dict(os.environ, {'HOME': str(self.home)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.root = self.home / '.finolabs/vibecode'
        self.root.mkdir(parents=True, exist_ok=True)
        self.host = self.root / 'host.md'
        self.matrix = self.root / 'decision-matrix.json'
        self.writer = load()
        self.dm = self.writer.dm

    def set_host(self, text):
        self.host.write_text(text)
        self.host.chmod(0o600)

    def cells(self, value, name='cells.json'):
        path = Path(self.temp.name) / name
        path.write_text(json.dumps(value))
        return str(path)

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.writer.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def token(self, out):
        return out.split('Token: ')[1].split()[0]

    def preview(self, value):
        code, out, err = self.cli('preview', '--cells', self.cells(value))
        self.assertEqual(code, 0, err)
        return out, self.token(out)

    def state(self):
        raw = self.matrix.read_bytes() if self.matrix.exists() else None
        return self.dm.source_state(self.host.read_text(), raw, date.fromisoformat(TODAY))

    def backups(self):
        return sorted(self.root.glob('decision-matrix.json.bak-*'))


class Apply(Base):
    def setUp(self):
        super().setUp()
        self.set_host(BARE)

    def test_apply_needs_the_matching_token_and_never_touches_host(self):
        before = self.host.read_bytes()
        out, token = self.preview(DOCS)
        self.assertIn('Nothing written', out)
        self.assertIn('| review.docs | 1 | codex gpt-6.2-sol medium > claude claude-opus-5-5 medium |', out)
        self.assertFalse(self.matrix.exists())
        code, _, err = self.cli('apply', '--cells', self.cells(DOCS), '--yes', '0' * 64)
        self.assertEqual(code, 3)
        self.assertIn('preview stale', err)
        self.assertFalse(self.matrix.exists())
        code, out, err = self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.state().state, 'matrix')
        self.assertEqual(self.matrix.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.host.read_bytes(), before)
        self.assertEqual(self.backups(), [])

    def test_host_edited_after_preview_refuses(self):
        _, token = self.preview(DOCS)
        self.set_host(BARE + '## Other\n\nedited\n')
        code, _, err = self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)
        self.assertEqual(code, 3)
        self.assertIn('preview stale', err)
        self.assertFalse(self.matrix.exists())

    def test_concurrent_setup_refuses(self):
        _, token = self.preview(DOCS)
        fd = os.open(self.root, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        code, _, err = self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)
        self.assertEqual(code, 3)
        self.assertIn('setup busy', err)
        self.assertFalse(self.matrix.exists())

    def test_backups_are_kept_and_capped_at_five(self):
        for index in range(7):
            value = DOCS if index % 2 == 0 else DOCS_ALT
            _, token = self.preview(value)
            code, _, err = self.cli('apply', '--cells', self.cells(value), '--yes', token)
            self.assertEqual(code, 0, err)
        found = self.backups()
        self.assertEqual(len(found), 5)
        for path in found:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.dm.check(path.read_bytes(), BARE, date.fromisoformat(TODAY))
        self.assertEqual(list(self.root.glob('.matrix-*')), [])

    def test_product_rules_refuse_with_the_rule_name(self):
        cases = {
            'no high or above for volume shapes':
                {'implement.migrate': {'1-4': [C('codex', 'gpt-6.2-sol', 'high'), C('claude', 'claude-opus-5-5', 'medium')],
                                       '5': {'plan': True, 'run': [C('codex', 'gpt-6.2-sol', 'medium')]}}},
            'xhigh and max are never a first pick':
                {'review.code': {'1-5': [C('codex', 'gpt-6.2-sol', 'xhigh'), C('claude', 'claude-opus-5-5', 'medium')]}},
            'Fable from level 4 and Mythos at level 5 only':
                {'review.code': {'1-5': [C('claude', 'claude-fable-5-2', 'medium'), C('codex', 'gpt-6.2-sol', 'medium')]}},
            'pin and when are written only by convert':
                {'review.code': {'1-5': [dict(C('codex', 'gpt-6.2-sol', 'medium'), pin='default'),
                                         C('claude', 'claude-opus-5-5', 'medium')]}},
        }
        for rule, rows in cases.items():
            with self.subTest(rule=rule):
                code, _, err = self.cli('preview', '--cells', self.cells({'rows': rows}))
                self.assertEqual(code, 3)
                self.assertIn('refused by product rule: ' + rule, err)
        self.assertFalse(self.matrix.exists())

    def test_ceiling_bypass_warns_once(self):
        rows = {'review.code': {'1-5': [C('codex', 'gpt-6.2-sol', 'high'), C('claude', 'claude-opus-5-5', 'medium')]},
                'review.security': {'1-5': [C('codex', 'gpt-6.2-sol', 'high'), C('claude', 'claude-opus-5-5', 'medium')]}}
        out, _ = self.preview({'rows': rows})
        self.assertEqual(out.count('Warning: these confirmed cells bypass the default first-dispatch effort ceiling'), 1)
        self.assertIn('review.code 1-5, review.security 1-5', out)

    def test_thin_row_is_shown_and_written_only_as_previewed(self):
        thin = {'rows': {'review.docs': {'1-5': [C('codex', 'gpt-6.2-sol', 'medium')]}}}
        out, token = self.preview(thin)
        self.assertIn('thin row review.docs 1-5', out)
        code, _, err = self.cli('apply', '--cells', self.cells(thin), '--yes', token)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.state().thin, ['review.docs 1-5'])

    def test_newer_schema_is_unsupported_and_apply_refuses(self):
        self.matrix.write_text(json.dumps({'schema': 2}))
        self.matrix.chmod(0o600)
        self.set_host(LEGACY)
        source = self.state()
        self.assertEqual(source.state, 'unsupported')
        self.assertTrue(source.legacy)
        code, _, err = self.cli('preview', '--cells', self.cells(DOCS))
        self.assertEqual(code, 3)
        self.assertIn('newer version', err)

    def test_legacy_section_must_convert_first(self):
        self.set_host(LEGACY)
        code, _, err = self.cli('preview', '--cells', self.cells(DOCS))
        self.assertEqual(code, 3)
        self.assertIn('convert first', err)


class Faults(Base):
    """Fault injection on apply, convert and rollback: a crash before and after the rename."""

    def setUp(self):
        super().setUp()
        self.set_host(BARE)
        _, token = self.preview(DOCS)
        self.assertEqual(self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)[0], 0)
        self.old = self.matrix.read_bytes()

    def crash(self, after):
        real = os.replace

        def replace(src, dst, **kwargs):
            if dst == 'decision-matrix.json':
                if after:
                    real(src, dst, **kwargs)
                raise OSError('injected crash')
            return real(src, dst, **kwargs)
        return mock.patch.object(self.writer.os, 'replace', side_effect=replace)

    def assert_usable(self):
        self.assertEqual(self.state().state, 'matrix')
        self.assertEqual(list(self.root.glob('.matrix-*')), [])

    def test_apply_crash_before_and_after_rename(self):
        _, token = self.preview(DOCS_ALT)
        with self.crash(after=False):
            self.assertEqual(self.cli('apply', '--cells', self.cells(DOCS_ALT), '--yes', token)[0], 1)
        self.assertEqual(self.matrix.read_bytes(), self.old)
        self.assert_usable()
        _, token = self.preview(DOCS_ALT)
        with self.crash(after=True):
            self.assertEqual(self.cli('apply', '--cells', self.cells(DOCS_ALT), '--yes', token)[0], 1)
        self.assertNotEqual(self.matrix.read_bytes(), self.old)
        self.assert_usable()

    def test_rollback_crash_before_and_after_rename(self):
        _, token = self.preview(DOCS_ALT)
        self.assertEqual(self.cli('apply', '--cells', self.cells(DOCS_ALT), '--yes', token)[0], 0)
        current = self.matrix.read_bytes()
        name = self.backups()[-1].name
        code, out, err = self.cli('rollback', '--to', name)
        self.assertEqual(code, 0, err)
        token = self.token(out)
        with self.crash(after=False):
            self.assertEqual(self.cli('rollback', '--to', name, '--yes', token)[0], 1)
        self.assertEqual(self.matrix.read_bytes(), current)
        self.assert_usable()
        code, out, _ = self.cli('rollback', '--to', name)
        with self.crash(after=True):
            self.assertEqual(self.cli('rollback', '--to', name, '--yes', self.token(out))[0], 1)
        self.assertEqual(self.matrix.read_bytes(), self.old)
        self.assert_usable()

    def test_check_failure_before_rename_keeps_the_old_file(self):
        _, token = self.preview(DOCS_ALT)
        with mock.patch.object(self.writer.dm, 'check', side_effect=self.dm.Refused('bad cell')):
            code, _, err = self.cli('apply', '--cells', self.cells(DOCS_ALT), '--yes', token)
        self.assertEqual(code, 3)
        self.assertIn('matrix invalid: bad cell', err)
        self.assertEqual(self.matrix.read_bytes(), self.old)


class Convert(Base):
    def setUp(self):
        super().setUp()
        self.set_host(LEGACY)

    def test_convert_previews_classes_then_writes_only_the_file(self):
        before = self.host.read_bytes()
        legacy = self.dm.Context(LEGACY, None, 'legacy')
        old = {(row, level): self.dm.configured_entries(legacy, self.dm.Source('legacy'), row, level)[0]
               for row in ('implement.feature', 'review.code') for level in range(1, 6)}
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        self.assertIn('expected change 3 (level-5 implement cells plan first)', out)
        self.assertIn('expected change 5 (--retry follows part D5): every row', out)
        self.assertFalse(self.matrix.exists())
        code, _, err = self.cli('convert', '--yes', '1' * 64)
        self.assertEqual(code, 3)
        self.assertIn('preview stale', err)
        code, _, err = self.cli('convert', '--yes', self.token(out))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.host.read_bytes(), before)
        self.assertEqual(self.state().state, 'matrix')
        # Compatibility: an older plugin ignores the file and reads the intact section, which routes as before.
        older = self.dm.source_state(self.host.read_text(), None, date.fromisoformat(TODAY))
        self.assertEqual(older.state, 'legacy')
        for (row, level), entries in old.items():
            again = self.dm.configured_entries(legacy, older, row, level)[0]
            self.assertEqual([(e.install, e.model, e.effort) for e in again],
                             [(e.install, e.model, e.effort) for e in entries])
        self.assertEqual(self.cli('convert')[0], 3)

    def test_what_cannot_convert_writes_nothing(self):
        self.set_host(host(['claude: levels 1-5; model claude-sonnet-5-5', 'codex: levels 5-5']))
        code, out, _ = self.cli('convert')
        self.assertEqual(code, 3)
        self.assertIn('not converted: mechanical level 5', out)
        self.assertFalse(self.matrix.exists())

    def test_convert_adds_no_candidate_and_shows_thin_lists(self):
        self.set_host(host(['codex: levels 1-5; model gpt-6.2-sol; roles code-review']))
        data, _ = self.dm.convert_legacy(self.host.read_text(), date.fromisoformat(TODAY))
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        self.cli('convert', '--yes', self.token(out))
        self.assertEqual(json.loads(self.matrix.read_text())['rows'], data['rows'])
        if self.state().thin:
            self.assertIn('conversion adds no candidate', out)

    def test_concurrent_setup_refuses_convert(self):
        code, out, _ = self.cli('convert')
        fd = os.open(self.root, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        code, _, err = self.cli('convert', '--yes', self.token(out))
        self.assertEqual(code, 3)
        self.assertIn('setup busy', err)
        self.assertFalse(self.matrix.exists())

    def test_convert_crash_before_rename_writes_nothing(self):
        code, out, _ = self.cli('convert')
        real = os.replace

        def replace(src, dst, **kwargs):
            if dst == 'decision-matrix.json':
                raise OSError('injected crash')
            return real(src, dst, **kwargs)
        with mock.patch.object(self.writer.os, 'replace', side_effect=replace):
            self.assertEqual(self.cli('convert', '--yes', self.token(out))[0], 1)
        self.assertFalse(self.matrix.exists())
        self.assertEqual(self.state().state, 'legacy')
        self.assertEqual(list(self.root.glob('.matrix-*')), [])


class Rollback(Base):
    def test_rollback_to_none_needs_a_usable_section(self):
        self.set_host(LEGACY)
        code, out, _ = self.cli('convert')
        self.cli('convert', '--yes', self.token(out))
        code, out, err = self.cli('rollback', '--none')
        self.assertEqual(code, 0, err)
        code, _, err = self.cli('rollback', '--none', '--yes', self.token(out))
        self.assertEqual(code, 0, err)
        self.assertFalse(self.matrix.exists())
        self.assertEqual(self.state().state, 'legacy')
        self.assertEqual(len(self.backups()), 1)

    def test_no_rollback_target(self):
        self.set_host(BARE)
        code, out, _ = self.cli('rollback')
        self.assertEqual(code, 3)
        out, token = self.preview(DOCS)
        self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)
        code, out, _ = self.cli('rollback')
        self.assertEqual(code, 3)
        self.assertIn('no rollback target', out)
        code, _, err = self.cli('rollback', '--none')
        self.assertEqual(code, 3)
        self.assertIn('no rollback target', err)
        code, _, err = self.cli('rollback', '--to', 'decision-matrix.json.bak-20261209T000000')
        self.assertEqual(code, 3)
        self.assertIn('backup missing', err)

    def test_a_backup_that_fails_check_is_refused(self):
        self.set_host(BARE)
        _, token = self.preview(DOCS)
        self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)
        bad = self.root / 'decision-matrix.json.bak-20261201T000000'
        bad.write_text('{"schema": 1}')
        bad.chmod(0o600)
        code, out, _ = self.cli('rollback')
        self.assertNotIn(bad.name, out)
        code, _, err = self.cli('rollback', '--to', bad.name)
        self.assertEqual(code, 3)
        self.assertIn('matrix invalid', err)


class Propose(Base):
    def test_propose_fills_lists_to_two_and_passes_check(self):
        self.set_host(BARE)
        prefs = self.cells({'cost': 'balanced', 'avoid': {'reviews': ['antigravity']}}, 'prefs.json')
        code, out, err = self.cli('propose', '--prefs', prefs)
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result['evidence'])
        rows = result['cells']['rows']
        for row, cells in rows.items():
            for key, cell in cells.items():
                for items in self.writer.lists(cell):
                    self.assertLessEqual(len(items), 4, (row, key))
                    if not any(line.startswith(f'thin row {row} {key}:') for line in result['thin']):
                        self.assertGreaterEqual(len(items), 2, (row, key))
        self.assertTrue(all(c['install'] != 'antigravity' for cells in (rows.get('review.code') or {}).values()
                            for c in cells))
        out, token = self.preview(result['cells'])
        self.assertEqual(self.cli('apply', '--cells', self.cells(result['cells']), '--yes', token)[0], 0)
        self.assertEqual(self.state().state, 'matrix')

    def test_bad_preferences_refused(self):
        self.set_host(BARE)
        code, _, err = self.cli('propose', '--prefs', self.cells({'cost': 'cheap'}, 'prefs.json'))
        self.assertEqual(code, 3)
        self.assertIn('preferences invalid', err)


class Discover(Base):
    def test_discover_and_drift(self):
        self.set_host(BARE)
        code, out, err = self.cli('discover')
        result = json.loads(out)
        self.assertEqual(result['source'], 'none')
        self.assertIn('claude', [i['name'] for i in result['installs']])
        code, out, _ = self.cli('drift')
        self.assertEqual(code, 0)
        self.assertIn('drift source=none', out)
        _, token = self.preview(DOCS)
        self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)
        code, out, _ = self.cli('drift')
        self.assertIn('drift source=matrix', out)
        self.assertIn('no drift', out)


def load_script(name):
    spec = importlib.util.spec_from_file_location(name + '_writer_test', ROOT / f'skills/setup/scripts/{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DoctorAndUpgrade(Base):
    """Doctor's decision matrix row (source state, refusal class, leftover section, project override, grid) and the
    `decision-matrix` upgrade step."""

    def setUp(self):
        super().setUp()
        self.checkup = load_script('checkup')
        self.upgrade = load_script('upgrade_state')

    def row(self, root=None):
        return self.checkup.decision_matrix_evidence('ok', self.host.read_text(), root)

    def step(self, name='decision-matrix'):
        return self.upgrade.state(name)

    def convert(self):
        code, out, _ = self.cli('convert')
        self.assertEqual(self.cli('convert', '--yes', self.token(out))[0], 0)

    def test_states_leftover_section_and_upgrade_step(self):
        self.set_host(BARE)
        self.assertIn('source=none', self.row()['reason'])
        self.assertEqual(self.step(), self.upgrade.NOT_APPLICABLE)
        self.set_host(LEGACY)
        self.assertIn('source=legacy;', self.row()['reason'])
        self.assertEqual(self.step(), self.upgrade.OPEN)
        self.convert()
        row = self.row()
        self.assertEqual(row['status'], 'ok')
        self.assertIn('source=matrix', row['reason'])
        self.assertIn('leftover ## Assignment matrix', row['reason'])
        self.assertEqual(self.step(), self.upgrade.DONE)
        self.assertEqual(self.step('levels'), self.upgrade.DONE)
        self.set_host(LEGACY + '- antigravity: levels 1-5\n')
        row = self.row()
        self.assertEqual((row['status'], row['reason'].split(';')[0]), ('missing', 'source=legacy-newer'))
        self.assertEqual(self.step(), self.upgrade.OPEN)

    def test_invalid_and_unsupported_show_the_class(self):
        self.set_host(LEGACY)
        self.matrix.write_text('{"schema": 1, "bogus": 1}')
        self.matrix.chmod(0o600)
        row = self.row()
        self.assertEqual(row['status'], 'missing')
        self.assertIn('refusal class unknown key', row['reason'])
        self.assertIn('/setup delegation', row['reason'])
        self.matrix.write_text('{"schema": 9}')
        self.assertIn('source=unsupported', self.row()['reason'])
        self.assertEqual(self.step(), self.upgrade.DONE)

    def test_project_override_and_grid(self):
        self.set_host(BARE)
        _, token = self.preview(DOCS)
        self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)
        repo = Path(self.temp.name) / 'repo'
        with mock.patch.object(self.dm, 'read_override', return_value=(None, 'project override invalid: forbidden row')):
            row = self.row(repo)
            grid = self.checkup.decision_matrix_grid(repo)
        self.assertEqual(row['status'], 'missing')
        self.assertIn('this repository: project override invalid: forbidden row', row['reason'])
        self.assertEqual(grid[0], 'project override invalid: forbidden row')
        self.assertIn('| review.docs | 3 | codex gpt-6.2-sol medium > claude claude-opus-5-5 medium |', grid)


if __name__ == '__main__':
    unittest.main()
