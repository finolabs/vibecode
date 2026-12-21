"""The decision matrix writer of `matrix_setup.py` (docs/specs/decision-matrix.md parts I, J2, J4, L item 4).

Synthetic accounts and install names only. Covers the preview token, the setup lock, backups, product-rule refusals,
the one-time ceiling warning, thin rows, conversion, rollback, the compatibility checks and fault injection."""
import contextlib
from copy import deepcopy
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

    def test_preview_diffs_only_changed_candidates_and_binds_the_payload(self):
        _, token = self.preview(DOCS)
        self.assertEqual(self.cli('apply', '--cells', self.cells(DOCS), '--yes', token)[0], 0)
        edit = {'rows': {'review.docs': {'1-2': DOCS['rows']['review.docs']['1-5'],
                                         '3': DOCS_ALT['rows']['review.docs']['1-5'],
                                         '4-5': DOCS['rows']['review.docs']['1-5']}}}
        before = self.matrix.read_bytes()
        out, token = self.preview(edit)
        codex = 'run:codex gpt-6.2-sol medium'
        claude = 'run:claude claude-opus-5-5 medium'
        self.assertEqual([line for line in out.splitlines() if line.startswith('parity ')],
                         [f'parity review.docs 3: {codex} > {claude} -> {claude} > {codex}'])
        code, _, err = self.cli('apply', '--cells', self.cells(DOCS_ALT), '--yes', token)
        self.assertEqual(code, 3)
        self.assertIn('preview stale', err)
        self.assertEqual(self.matrix.read_bytes(), before)
        self.assertEqual(self.cli('apply', '--cells', self.cells(edit), '--yes', token)[0], 0)
        self.assertEqual(self.state().data['rows']['review.docs'], edit['rows']['review.docs'])

    def test_preview_diffs_a_changed_work_type_with_the_same_untyped_cell(self):
        candidates = DOCS['rows']['review.docs']['1-5']
        installs = {item['install']: {'levels': [1, 5], 'works_on': ['frontend']} for item in candidates}
        levels = {'1-2': candidates, '3': candidates, '4': candidates, '5': {'plan': True, 'run': candidates}}
        original = {'installs': installs, 'rows': {'implement.fix': levels}}
        _, token = self.preview(original)
        self.assertEqual(self.cli('apply', '--cells', self.cells(original), '--yes', token)[0], 0)
        typed = {'rows': {'implement.fix': {**levels,
                                           '3': {'types': {'*': candidates, 'frontend': candidates[::-1]}}}}}
        out, _ = self.preview(typed)
        codex = 'run:codex gpt-6.2-sol medium'
        claude = 'run:claude claude-opus-5-5 medium'
        self.assertEqual([line for line in out.splitlines() if line.startswith('parity ')],
                         [f'parity implement.fix 3 (frontend): {codex} > {claude} -> {claude} > {codex}'])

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

    def test_a_confirmed_list_has_no_maximum(self):
        nine = [C('codex', 'gpt-6.2-sol', 'medium'), C('claude', 'claude-opus-5-5', 'medium'),
                C('antigravity', 'gemini-4-neon', 'medium'), C('codex', 'gpt-6.2-astra', 'medium'),
                C('claude', 'claude-sonnet-5-5', 'medium'), C('antigravity', 'gemini-4-carbon', 'medium'),
                C('codex', 'gpt-6.1-terra', 'medium'), C('claude', 'claude-haiku-5-5', 'low'),
                C('antigravity', 'claude-opus-5-5', 'medium')]
        cells = {'rows': {'review.docs': {'1-5': nine}}}
        out, token = self.preview(cells)
        self.assertNotIn('thin row review.docs', out)
        self.assertEqual(self.cli('apply', '--cells', self.cells(cells), '--yes', token)[0], 0)
        self.assertEqual(self.state().data['rows']['review.docs']['1-5'], nine)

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
        # Security B4: convert refuses the same file before any backup or publish, preview and write alike.
        newer = self.matrix.read_bytes()
        for args in (('convert',), ('convert', '--yes', '0' * 64)):
            code, _, err = self.cli(*args)
            self.assertEqual(code, 3)
            self.assertIn('matrix written by a newer version; update the plugin', err)
        self.assertEqual(self.matrix.read_bytes(), newer)
        self.assertEqual(self.backups(), [])

    def test_a_rejected_file_is_never_shown_as_an_unset_matrix(self):
        """Code B6: show and recommend surface part E7's state, not an unset or legacy assignment matrix."""
        for raw, state, note in ((b'{"schema": 1, "bogus": 1}', 'invalid', 'no route, run /setup delegation'),
                                 (json.dumps({'schema': 2}).encode(), 'unsupported', 'update the plugin')):
            self.matrix.write_bytes(raw)
            self.matrix.chmod(0o600)
            code, out, _ = self.cli('show')
            self.assertEqual(code, 3)
            self.assertTrue(out.startswith(f'source={state}; '), out)
            self.assertIn(note, out)
            self.assertNotIn('not set', out)
            code, out, _ = self.cli('recommend')
            result = json.loads(out)
            self.assertFalse(result['recommend'])
            self.assertEqual(result['source'], state)
            self.assertIn(note, result['reason'])
        self.set_host(LEGACY)  # with a usable section the legacy reader routes, and the state is said first
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith('source=unsupported; matrix written by a newer version; routing reads'), out)

    def test_legacy_section_with_a_role_twin_must_convert_first(self):
        fields = 'levels 3-5; model gpt-6.2-sol'
        self.set_host(host([f'codex: {fields}; roles code-review', f'codexalt: {fields}', 'claude: levels 1-5']))
        before = self.host.read_bytes()
        code, _, err = self.cli('preview', '--cells', self.cells(DOCS))
        self.assertEqual(code, 3)
        self.assertIn('convert first', err)
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, out + err)
        code, _, err = self.cli('convert', '--yes', self.token(out))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.host.read_bytes(), before)
        self.preview(DOCS)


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

    def test_reconvert_keeps_gateway_ids_only_for_retained_installs(self):
        gateways = ['auto/coding:fast', 'auto/best-coding']
        kept = 'claudegw: levels 1-5'
        removed = 'claudegone: levels 1-5'
        holder = 'codex: levels 1-5; roles code-review'
        self.set_host(host([holder, kept, removed]))
        self.matrix.write_text(json.dumps({
            'schema': 1, 'consent': TODAY,
            'source': {'legacy_digest': self.dm.legacy_digest(self.host.read_text()), 'converted': TODAY},
            'installs': {'codex': {'levels': [1, 5]},
                         'claudegw': {'levels': [1, 5], 'gateway': gateways},
                         'claudegone': {'levels': [1, 5], 'gateway': ['old/model']}},
            'rows': {},
        }))
        self.assertEqual(self.state().state, 'matrix')
        self.set_host(host([holder, kept]))
        self.assertEqual(self.state().state, 'legacy-newer')
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        code, _, err = self.cli('convert', '--yes', self.token(out))
        self.assertEqual(code, 0, err)
        data = self.state().data
        self.assertEqual(data['installs']['claudegw'].get('gateway'), gateways)
        self.assertNotIn('claudegone', data['installs'])
        self.preview({'rows': {'implement.fix': {
            '1-4': [C('claudegw', gateways[0], 'medium')],
            '5': {'plan': True, 'run': [C('claudegw', gateways[1], 'medium')]},
        }}})

    def test_apply_keeps_a_slot_and_its_holder_when_another_candidate_is_removed(self):
        self.set_host(host(['codex: levels 1-5; roles advisor', 'claude: levels 1-5', 'codexalt: levels 1-5']))
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.cli('convert', '--yes', self.token(out))[0], 0)
        data = json.loads(self.matrix.read_text())
        primary = dict(C('codex', 'gpt-6.2-sol', 'medium'), pin='default')
        fallback = dict(C('codex', 'gpt-6.2-astra', 'medium'), when='then')
        other = C('claude', 'claude-opus-5-5', 'medium')
        slot = [primary, fallback]
        advisor = {'holder': 'codex', '1-5': [other, *slot]}
        fix = {'1-4': {'types': {'*': [other, *slot], 'frontend': [other]}}, '5': {'plan': True, 'run': [other]}}
        data['rows'].update({'advisor': advisor, 'implement.fix': fix})
        self.matrix.write_text(json.dumps(data))
        self.assertEqual(self.state().state, 'matrix')

        cases = (
            ('holder', {'advisor': dict(advisor, holder='claude')}),
            ('pin and when', {'advisor': {'holder': 'codex', '1-5': [primary, dict(fallback, effort='low')]}}),
            ('pin and when', {'advisor': {'holder': 'codex', '1-5': [dict(primary, effort='low'), fallback]}}),
            ('pin and when', {'advisor': {'holder': 'codex', '1': slot, '2-5': [other]}}),
            ('pin and when', {'review.docs': {'1-5': slot}}),
            ('pin and when', {'implement.fix': dict(fix, **{'1-4': {'types': {'*': [other], 'frontend': slot}}})}),
        )
        for field, rows in cases:
            with self.subTest(rows=rows):
                code, _, err = self.cli('preview', '--cells', self.cells({'rows': rows}))
                self.assertEqual(code, 3)
                self.assertIn(f'{field} is written only by convert' if field == 'holder' else
                              'pin and when are written only by convert', err)

        edited = deepcopy(fix)
        edited['1-4']['types']['*'].pop(0)
        rows = {'advisor': {'holder': 'codex', '1-5': slot}, 'implement.fix': edited}
        value = {'rows': rows}
        _, token = self.preview(value)
        code, _, err = self.cli('apply', '--cells', self.cells(value), '--yes', token)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.matrix.read_text())['rows'], dict(data['rows'], **rows))

    def test_edit_keeps_an_unchanged_high_effort_volume_candidate(self):
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.cli('convert', '--yes', self.token(out))[0], 0)
        data = json.loads(self.matrix.read_text())
        high, other = C('codex', 'gpt-6.2-sol', 'high'), C('claude', 'claude-opus-5-5', 'medium')
        tail = {'5': {'plan': True, 'run': [other]}}
        data['rows']['implement.mechanical'] = {'1-4': [other, high], **tail}
        self.matrix.write_text(json.dumps(data))
        self.assertEqual(self.state().state, 'matrix')
        code, _, err = self.cli('preview', '--cells', self.cells({'rows': {'implement.mechanical': {'1-4': [high], **tail}}}))
        self.assertEqual(code, 0, err)
        for cells in ([other, dict(high, model='gpt-6.2-astra')], [dict(other, effort='high'), high]):
            with self.subTest(cells=cells):
                code, _, err = self.cli('preview', '--cells',
                                        self.cells({'rows': {'implement.mechanical': {'1-4': cells, **tail}}}))
                self.assertEqual(code, 3)
                self.assertIn('no high or above for volume shapes', err)

    def test_convert_previews_classes_then_writes_only_the_file(self):
        before = self.host.read_bytes()
        legacy = self.dm.Context(LEGACY, None, 'legacy')
        old = {(row, level): self.dm.configured_entries(legacy, self.dm.Source('legacy'), row, level)[0]
               for row in ('implement.feature', 'review.code') for level in range(1, 6)}
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        self.assertIn('expected change 3 (level-5 implement cells plan first)', out)
        line, = [line for line in out.splitlines() if line.startswith('parity implement.feature 5: ')]
        before_line, after_line = line.split(' -> ')
        self.assertIn('run:codex gpt-6.2-sol ', before_line)
        self.assertIn('plan:', after_line)
        self.assertIn('run:codex gpt-6.2-sol ', after_line)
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

    def test_convert_names_a_second_install_without_an_unexpected_change(self):
        self.set_host(host(['claude: levels 1-5', 'codex: levels 1-5; model gpt-6.2-sol',
                            'codexalt: levels 1-5; model gpt-6.2-sol']))
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        self.assertIn('expected change 7 (lists another install for the same model family and model)', out)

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

    def test_rollback_to_legacy_crashes_around_backup_and_removal(self):
        self.set_host(LEGACY)
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.cli('convert', '--yes', self.token(out))[0], 0)
        original = self.matrix.read_bytes()
        host_before = self.host.read_bytes()
        replace, unlink = os.replace, os.unlink
        for operation, after, backup_count, state in (
                ('backup', False, 0, 'matrix'), ('backup', True, 1, 'matrix'),
                ('remove', False, 2, 'matrix'), ('remove', True, 3, 'legacy')):
            with self.subTest(operation=operation, after=after):
                code, out, err = self.cli('rollback', '--none')
                self.assertEqual(code, 0, err)

                def crash_replace(src, dst, **kwargs):
                    if operation == 'backup' and dst.startswith('decision-matrix.json.bak-'):
                        if after:
                            replace(src, dst, **kwargs)
                        raise OSError('injected backup failure')
                    return replace(src, dst, **kwargs)

                def crash_unlink(name, **kwargs):
                    if operation == 'remove' and name == 'decision-matrix.json':
                        if after:
                            unlink(name, **kwargs)
                        raise OSError('injected removal failure')
                    return unlink(name, **kwargs)

                with mock.patch.object(self.writer.os, 'replace', side_effect=crash_replace), \
                        mock.patch.object(self.writer.os, 'unlink', side_effect=crash_unlink):
                    self.assertEqual(self.cli('rollback', '--none', '--yes', self.token(out))[0], 1)
                self.assertEqual(self.host.read_bytes(), host_before)
                self.assertEqual(self.state().state, state)
                self.assertEqual(self.matrix.read_bytes() if self.matrix.exists() else None,
                                 original if state == 'matrix' else None)
                self.assertEqual([backup.read_bytes() for backup in self.backups()], [original] * backup_count)
                self.assertEqual(list(self.root.glob('.matrix-*')), [])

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


def bench(name, klass, read, scores, rows=('implement.fix',)):
    return {'name': name, 'class': klass, 'read': read, 'rows': list(rows), 'scores': scores}


CLASSES = ['standardized-harness', 'independent-measurement', 'vendor-reported']


class Method(Base):
    """Part D2: one cohort source per row by class, the tie margin of proposal P1 and the ledger minimum of P2."""

    def order(self, items, benches, row='implement.fix'):
        evidence = {'classes': CLASSES, 'tie_margin': 2, 'benchmarks': benches}
        ranked, lines = self.writer.evidence_order(row, items, {'claude': 0, 'codex': 1}, evidence)
        return [self.writer.name_of(item) for item in ranked], [lines[id(item)] for item in ranked]

    def test_the_highest_class_is_the_cohort_source_even_when_it_covers_fewer(self):
        items = [C('claude', 'model-a', 'medium'), C('codex', 'model-b', 'medium'), C('codex', 'model-c', 'medium')]
        benches = [bench('Vendor', 'vendor-reported', '2026-12-08', {'model-a': 99, 'model-b': 10, 'model-c': 50}),
                   bench('Measured', 'independent-measurement', '2026-12-01',
                         {'model-a': 10, 'model-b': 90, 'model-c': 50}),
                   bench('Harness', 'standardized-harness', '2026-11-01', {'model-a': 40, 'model-b': 70})]
        names, lines = self.order(items, benches)
        self.assertEqual(names, ['codex model-b medium', 'claude model-a medium', 'codex model-c medium'])
        self.assertTrue(lines[0].startswith('Harness (standardized-harness, read 2026-11-01) 70'))
        self.assertTrue(lines[2].startswith('incomparable'))  # never placed against the others, never averaged
        names, _ = self.order(items, benches[:2])  # without the harness: independent above vendor-reported
        self.assertEqual(names[0], 'codex model-b medium')
        names, lines = self.order(items, [benches[0], bench('Other', 'other', '2026-12-09', {'model-c': 100})])
        self.assertEqual(names[0], 'claude model-a medium')  # an unknown class is never a source
        names, lines = self.order(items, [bench('Thin', 'vendor-reported', '2026-12-08', {'model-a': 1}),
                                          bench('Elsewhere', 'vendor-reported', '2026-12-08',
                                                {'model-a': 1, 'model-b': 2}, rows=('plan',))])
        self.assertEqual(names, ['claude model-a medium', 'codex model-b medium', 'codex model-c medium'])
        self.assertTrue(all(line.startswith('no evidence') for line in lines))

    def test_a_tie_goes_to_the_newer_reading_and_an_effort_key_wins(self):
        items = [C('claude', 'model-a', 'medium'), C('claude', 'model-a', 'high'), C('codex', 'model-b', 'medium')]
        older = bench('Older', 'vendor-reported', '2026-11-01', {'model-a': 90, 'model-b': 10})
        newer = bench('Newer', 'vendor-reported', '2026-12-01', {'model-a high': 80, 'model-a': 20, 'model-b': 50})
        names, lines = self.order(items, [older, newer])
        self.assertEqual(names, ['claude model-a high', 'codex model-b medium', 'claude model-a medium'])
        self.assertTrue(lines[0].startswith('Newer'))

    def test_tie_margin_of_two_points(self):
        groups = self.writer.tie_groups([(88.3, 'a'), (88.1, 'b'), (86.4, 'c'), (86.3, 'd'), (80.9, 'e')], 2)
        self.assertEqual(groups, [['a', 'b', 'c'], ['d'], ['e']])  # a new group starts 2 or more below its first
        items = [C('codex', 'model-b', 'medium'), C('claude', 'model-a', 'medium'), C('codex', 'model-c', 'medium')]
        names, lines = self.order(items, [bench('Measured', 'independent-measurement', '2026-12-06',
                                                {'model-a': 88.1, 'model-b': 88.3, 'model-c': 80.9})])
        # Within a tie group the cost is unknown, so `installs` order decides, and the line says so.
        self.assertEqual(names, ['claude model-a medium', 'codex model-b medium', 'codex model-c medium'])
        self.assertEqual([line.endswith('tie, cost unknown') for line in lines], [True, True, False])

    def ledger(self, runs):
        """`runs` maps (install, model, first-pass count, total) to finished level-2 implement.fix dispatches."""
        lines, n = [], 0
        for (install, model), (first, total) in runs.items():
            for i in range(total):
                n += 1
                lines.append({'event': 'start', 'id': f'd{n}', 'ts': '2026-12-01T10:00:00+00:00', 'row': 'implement.fix',
                              'level': 2, 'agent': install, 'model': model, 'effort': 'medium'})
                lines.append({'event': 'finish', 'id': f'd{n}', 'ts': '2026-12-01T11:00:00+00:00',
                              'outcome': 'accepted', 'rework_rounds': 0 if i < first else 1})
        path = self.root / 'ledger.jsonl'
        path.write_text(''.join(json.dumps(line) + '\n' for line in lines))
        path.chmod(0o600)

    def ledger_order(self, runs):
        self.set_host(BARE)
        self.ledger(runs)
        stats = self.writer.ledger_stats(date.fromisoformat(TODAY))
        items = [C('claude', 'claude-sonnet-5-5', 'medium'), C('codex', 'gpt-6.2-sol', 'medium')]
        order = self.writer.ledger_order('implement.fix', [2], items, stats)
        return None if order is None else [item['install'] for item in order]

    def test_the_ledger_overrides_only_past_the_minimum_sample_and_difference(self):
        self.assertEqual(self.ledger_order({('claude', 'claude-sonnet-5-5'): (10, 20),
                                            ('codex', 'gpt-6.2-sol'): (20, 20)}), ['codex', 'claude'])
        self.assertIsNone(self.ledger_order({('claude', 'claude-sonnet-5-5'): (10, 19),  # one candidate below 20
                                             ('codex', 'gpt-6.2-sol'): (20, 20)}))
        self.assertEqual(self.ledger_order({('claude', 'claude-sonnet-5-5'): (17, 20),  # 85% against 95%: a tie
                                            ('codex', 'gpt-6.2-sol'): (19, 20)}), ['claude', 'codex'])
        stats = self.writer.ledger_stats(date.fromisoformat('2027-03-15'))  # older than 90 days: not counted
        self.assertEqual(stats, {})
        self.assertIsNone(self.writer.ledger_order('review.code', [2], [C('claude', 'claude-sonnet-5-5', 'medium'),
                                                                       C('codex', 'gpt-6.2-sol', 'medium')],
                                                   self.writer.ledger_stats(date.fromisoformat(TODAY))))

    def test_propose_prints_one_evidence_line_per_candidate(self):
        self.set_host(BARE)
        code, out, err = self.cli('propose', '--prefs', self.cells({'cost': 'balanced'}, 'prefs.json'))
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        for row, cells in result['cells']['rows'].items():
            for key, cell in cells.items():
                for items in self.writer.lists(cell):
                    for item in items:
                        prefix = f"evidence {row} {key} {item['install']} {item['model']} {item['effort']}: "
                        self.assertEqual(sum(line.startswith(prefix) for line in result['evidence']), 1, prefix)
        self.assertTrue(any('(independent-measurement, read ' in line for line in result['evidence']))

    def propose_rows(self, prefs):
        code, out, err = self.cli('propose', '--prefs', self.cells(prefs, 'prefs.json'))
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def pooled(self):
        """A confirmed file whose two Codex installs share one pool."""
        self.set_host(BARE)
        pool = {'pool': 'codex-accounts', 'model': 'gpt-6.2-sol', 'effort': 'medium'}
        fix = [C('claude', 'claude-sonnet-5-5', 'medium'), pool]
        cells = {'installs': {'claude': {'levels': [1, 5]}, 'codex': {'levels': [1, 5]},
                              'codexalt': {'levels': [1, 5]}},
                 'pools': {'codex-accounts': ['codex', 'codexalt']},
                 'rows': {'implement.fix': {'1-4': fix, '5': {'plan': True, 'run': fix}}}}
        _, token = self.preview(cells)
        self.assertEqual(self.cli('apply', '--cells', self.cells(cells), '--yes', token)[0], 0)

    def test_a_catalog_alternative_outranks_the_defaults(self):
        """Part D2 step 1: the cohort is every eligible tuple, ranked before the cap, never the defaults padded."""
        self.set_host(BARE)
        result = self.propose_rows({'cost': 'balanced'})
        level2 = result['cells']['rows']['implement.fix']['2']
        # The shipped evidence ranks Astra and Opus above every level-2 default model (Sonnet, Sol, Hydrogen).
        self.assertEqual({c['model'] for c in level2[:2]}, {'gpt-6.2-astra', 'claude-opus-5-5'})
        self.assertEqual(len({(c['install'], c['model']) for c in level2[:2]}), 2)

    def test_a_pool_only_cohort_is_proposed(self):
        self.pooled()
        result = self.propose_rows({'cost': 'balanced', 'pool': True, 'avoid': {'implementation': ['claude']}})
        level2 = result['cells']['rows']['implement.fix']['2']
        self.assertTrue(level2)
        self.assertTrue(all(c.get('pool') == 'codex-accounts' and 'install' not in c for c in level2), level2)
        self.assertTrue(any(line.startswith('evidence implement.fix 2 codex-accounts ')
                            for line in result['evidence']))

    def cohort(self, installs, level, row='implement.fix'):
        self.set_host(BARE)
        data = {'schema': self.dm.SCHEMA, 'consent': TODAY, 'installs': installs, 'rows': {}}
        ctx = self.dm.Context(BARE, data, 'matrix')
        return self.writer.cohort(ctx, row, level, set(), 'balanced')

    def test_the_cohort_respects_level_bands(self):
        """Code B5: an install whose level band does not cover the cell is never proposed for it."""
        installs = {'claude': {'levels': [1, 5]}, 'codex': {'levels': [4, 5]}}
        self.assertEqual({c['install'] for c in self.cohort(installs, 2)}, {'claude'})
        self.assertIn('codex', {c['install'] for c in self.cohort(installs, 4)})

    def test_a_gateway_install_offers_its_own_served_ids(self):
        """Code B5 (part D1): a gateway install proposes only its own listed ids, never the catalog's models."""
        installs = {'claudegw': {'levels': [1, 5], 'gateway': ['vendor/model-x']}}
        items = self.cohort(installs, 3)
        self.assertTrue(items)
        self.assertEqual({(c['install'], c['model']) for c in items}, {('claudegw', 'vendor/model-x')})

    def test_drift_ledger_offers_a_typed_cell(self):
        """Code B5: drift reads each confirmed `types` list, not only plain and plan lists."""
        self.set_host(BARE)
        fix = [C('claude', 'claude-sonnet-5-5', 'medium'), C('codex', 'gpt-6.2-sol', 'medium')]
        typed = {'types': {'frontend': fix, '*': fix}}
        cells = {'rows': {'implement.fix': {'1-4': typed, '5': {'plan': True, 'run': fix}}}}
        _, token = self.preview(cells)
        self.assertEqual(self.cli('apply', '--cells', self.cells(cells), '--yes', token)[0], 0)
        self.ledger({('claude', 'claude-sonnet-5-5'): (10, 20), ('codex', 'gpt-6.2-sol'): (20, 20)})
        out = self.cli('drift', '--ledger')[1]
        self.assertIn('drift ledger implement.fix 1-4 type frontend: the ledger now meets the minimum sample; '
                      'recommended order codex gpt-6.2-sol medium > claude claude-sonnet-5-5 medium', out)
        self.assertIn('drift ledger implement.fix 1-4 type *: ', out)

    def test_drift_ledger_offers_a_pooled_cell(self):
        """Ledger samples are keyed by the dispatched install; a pool's candidate sums its members."""
        self.pooled()
        lines, n = [], 0
        for install, model, first, total in (('claude', 'claude-sonnet-5-5', 10, 20), ('codex', 'gpt-6.2-sol', 10, 10),
                                             ('codexalt', 'gpt-6.2-sol', 10, 10)):
            for i in range(total):
                n += 1
                lines.append({'event': 'start', 'id': f'd{n}', 'ts': '2026-12-01T10:00:00+00:00',
                              'row': 'implement.fix', 'level': 2, 'agent': install, 'model': model,
                              'effort': 'medium'})
                lines.append({'event': 'finish', 'id': f'd{n}', 'ts': '2026-12-01T11:00:00+00:00',
                              'outcome': 'accepted', 'rework_rounds': 0 if i < first else 1})
        path = self.root / 'ledger.jsonl'
        path.write_text(''.join(json.dumps(line) + '\n' for line in lines))
        path.chmod(0o600)
        self.assertIn('drift ledger implement.fix 1-4: the ledger now meets the minimum sample; recommended order '
                      'codex-accounts gpt-6.2-sol medium > claude claude-sonnet-5-5 medium',
                      self.cli('drift', '--ledger')[1])

    def test_drift_ledger_offers_a_cell_once_per_30_days(self):
        self.set_host(BARE)
        fix = [C('claude', 'claude-sonnet-5-5', 'medium'), C('codex', 'gpt-6.2-sol', 'medium')]
        cells = {'rows': {'implement.fix': {'1-4': fix, '5': {'plan': True, 'run': fix}}}}
        _, token = self.preview(cells)
        self.assertEqual(self.cli('apply', '--cells', self.cells(cells), '--yes', token)[0], 0)
        self.assertIn('no ledger drift', self.cli('drift', '--ledger')[1])
        self.ledger({('claude', 'claude-sonnet-5-5'): (10, 20), ('codex', 'gpt-6.2-sol'): (20, 20)})
        code, out, _ = self.cli('drift', '--ledger')
        self.assertEqual(code, 0)
        self.assertIn('drift ledger implement.fix 1-4: the ledger now meets the minimum sample; recommended order '
                      'codex gpt-6.2-sol medium > claude claude-sonnet-5-5 medium', out)
        self.assertNotIn('implement.fix 5', out)  # level 5 has no sample
        self.assertIn('no ledger drift', self.cli('drift', '--ledger')[1])  # offered once
        state = json.loads((self.root / 'state' / 'matrix-drift-offers.json').read_text())
        self.assertEqual(state, {'implement.fix 1-4': TODAY})  # row keys, ranges and dates only
        self.assertEqual((self.root / 'state' / 'matrix-drift-offers.json').stat().st_mode & 0o777, 0o600)
        self.writer.today = lambda: '2027-01-09'  # 31 days later: offered again
        self.assertIn('drift ledger implement.fix 1-4', self.cli('drift', '--ledger')[1])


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
        self.assertIn('/setup doctor offers the conversion', self.row()['reason'])  # the one advertised path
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
        self.assertIn('/setup doctor offers to convert again', row['reason'])
        self.assertEqual(self.step(), self.upgrade.OPEN)

    def test_invalid_and_unsupported_show_the_class(self):
        self.set_host(LEGACY)
        self.matrix.write_text('{"schema": 1, "bogus": 1}')
        self.matrix.chmod(0o600)
        row = self.row()
        self.assertEqual(row['status'], 'missing')
        self.assertIn('refusal class unknown key', row['reason'])
        self.assertIn('/setup delegation', row['reason'])
        self.assertEqual(self.step(), self.upgrade.OPEN)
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

    def test_an_approved_project_override_reaches_doctor_and_the_resolver(self):
        """Decision B24 / Q1 end to end: a real approved settings file, no mock of the approval or the check."""
        import subprocess
        import project_store as store
        fix = [C('claude', 'claude-opus-5-5', 'medium'), C('codex', 'gpt-6.2-sol', 'medium')]
        cells = {'rows': {'implement.fix': {'1-4': fix, '5': {'plan': True, 'run': fix}}}}
        self.set_host(BARE)
        _, token = self.preview(cells)
        self.assertEqual(self.cli('apply', '--cells', self.cells(cells), '--yes', token)[0], 0)
        repo = Path(os.path.realpath(self.temp.name)) / 'repo'
        repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(repo)], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        store.write_setting(repo, 'decision-matrix', {'rows': {'implement.fix': {'1-4': list(reversed(fix))}}})
        self.assertEqual(store.settings_state(repo)[0], 'approved')
        row = self.row(repo)
        self.assertEqual(row['status'], 'ok')
        self.assertIn('this repository: project override in force', row['reason'])
        self.assertIn('| implement.fix | 2 | codex gpt-6.2-sol medium > claude claude-opus-5-5 medium |',
                      self.checkup.decision_matrix_grid(repo))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.dm.main(['resolve', '--row', 'implement.fix', '--level', '2', '--repo', str(repo)])
        first = [line for line in out.getvalue().splitlines() if line.startswith(('claude ', 'codex '))][0]
        self.assertTrue(first.startswith('codex gpt-6.2-sol '), out.getvalue())


if __name__ == '__main__':
    unittest.main()
