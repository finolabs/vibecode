"""Machine settings transactions. All paths and backups belong to a temporary account."""
import contextlib
import datetime
import io
import json
import os
from pathlib import Path
import sys
from unittest import mock

from tests.settings_e2a_fixture import E2aRoot, REPO

sys.path.insert(0, str(REPO / 'skills/setup/scripts'))
import settings_writer as writer


class SettingsTransactions(E2aRoot):
    def setUp(self):
        super().setUp()
        self.day = datetime.date(2026, 11, 30)
        self.host('# Personal instructions\nKeep this.\n\n## Reviews\n- Auto-merge: on (2026-11-01)\n')

    def plan(self, op, **kwargs):
        return writer.transact(op, day=self.day, **kwargs)

    def save(self, op, approvals=(), **kwargs):
        plan = self.plan(op, **kwargs)
        return self.plan(op, token=plan.token, approvals=approvals, **kwargs)

    def backups(self, suffix):
        return sorted((self.root / writer.BACKUPS).glob('*-' + suffix))

    def test_convert_refuses_prose_without_creating_a_backup(self):
        raw = (REPO / 'tests/fixtures/settings/conversion/heavy_prose.md').read_bytes()
        self.host_path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'not converted: heavy_jobs ambiguous'):
            self.plan('convert')
        self.assertEqual(self.host_path.read_bytes(), raw)
        self.assertEqual(list(self.root.iterdir()), [self.host_path])

    def test_missing_host_conversion_keeps_progress_off(self):
        self.host_path.unlink()
        self.assertIsNone(writer.settings.project_progress())
        self.save('convert')
        self.assertFalse(json.loads(self.path.read_bytes())['project_progress']['enabled'])
        self.assertIsNone(writer.settings.project_progress())

    def test_over_cap_conversion_refuses_with_area_and_preserves_raw_host(self):
        raw = b'## Reviews\n' + b'x' * writer.settings.MAX_BYTES
        self.host_path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, '^not converted: reviews size$'):
            self.plan('convert')
        self.assertEqual(self.host_path.read_bytes(), raw)
        self.assertEqual(list(self.root.iterdir()), [self.host_path])

    def test_conversion_refuses_changed_afk_lease_inputs_and_notices_before_backup(self):
        initial = (REPO / 'tests/fixtures/settings/conversion/afk_retired.md').read_bytes()
        self.host_path.write_bytes(initial)
        convert = writer.settings.build_conversion
        for key, value in [('lease_hours', 12), ('notices', [])]:
            def drift(raw, day):
                intended, host = convert(raw, day)
                data = json.loads(intended)
                data['afk'][key] = value
                return writer.encode(data), host
            with self.subTest(key=key), mock.patch.object(writer.settings, 'build_conversion', side_effect=drift):
                with self.assertRaisesRegex(ValueError, '^afk digest changed$'):
                    self.plan('convert')
            self.assertEqual(self.host_path.read_bytes(), initial)
            self.assertEqual(list(self.root.iterdir()), [self.host_path])

    def test_conversion_keeps_persisted_active_away_lease_valid(self):
        import afk

        self.host((REPO / 'tests/fixtures/settings/conversion/afk_retired.md').read_text())
        applied, notices = afk.read_settings()
        self.assertEqual(len(notices), 2)
        start = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc).timestamp()
        lease = {'id': 'a' * 32, 'start': start, 'expiry': start + 3600,
                 'settings_hash': afk.digest(applied), 'repositories': ['b' * 64]}
        during_lease = lease['start'] + 60
        path = self.root / 'state/autopilot/lease.json'
        with afk.private_folder() as folder:
            afk.save_lease(folder, lease)
            self.assertEqual(afk.lease_guard(folder, during_lease), (None, lease, applied))
        original = path.read_bytes()

        self.save('convert')

        self.assertEqual(writer.settings.state('afk'), 'settings')
        self.assertEqual(path.read_bytes(), original)
        with afk.private_folder() as folder:
            self.assertEqual(afk.lease_guard(folder, during_lease), (None, lease, applied))
        self.assertEqual(afk.read_settings(), (applied, notices))

    def test_convert_preserves_canonical_mode_under_external_and_runtime_overrides(self):
        import mode
        import session_start
        from auto_gate import enabled
        from unittest import mock

        self.host('## Delegation mode\nmanual\n## Auto gate\non\n')
        external = self.home / 'external.md'
        external.write_text('## Delegation mode\nauto\n')
        with mock.patch.dict(os.environ, {'ORCHESTRATION_HOST_CONFIG': str(external), 'FNL_DELEGATION_MODE': 'auto'}):
            self.save('convert')
        with mock.patch.object(writer.settings, '_TEST_JSON_PATH', True):
            self.assertEqual(mode.effective()['delegation_mode'], 'manual')
            snap = writer.settings.load(canonical_only=True)
            self.assertFalse(enabled(lambda **options: writer.settings.delegation(snap, **options)))
            self.assertEqual(session_start.delegation_word(), 'manual')

    def test_confirmed_mode_follows_canonical_and_separate_paths_across_conversion(self):
        import mode
        from auto_gate import enabled

        def set_mode(value, separate=False):
            args = ['mode.py', 'set', '--delegation-mode', value]
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(sys, 'argv', args):
                mode.main()
            apply = args + ['--yes']
            if not separate:
                apply += ['--token', out.getvalue().split('Token: ')[1].splitlines()[0]]
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(sys, 'argv', apply):
                mode.main()

        self.host('## Delegation mode\nmanual\n## Auto gate\non\n')
        external = self.home / 'external.md'
        external.write_text('## Delegation mode\nsuggest\n')
        for converted in (False, True):
            if converted:
                self.save('convert')
                self.host_path.write_bytes(self.host_path.read_bytes() + b'## Delegation mode\nmanual\n')
            for override in ({}, {'ORCHESTRATION_HOST_CONFIG': str(self.host_path)}):
                with self.subTest(converted=converted, override=bool(override)), mock.patch.dict(os.environ, override):
                    before_host = self.host_path.read_bytes()
                    set_mode('auto')
                    self.assertEqual(mode.effective()['delegation_mode'], 'auto')
                    self.assertTrue(enabled(mode.effective))
                    if converted:
                        self.assertEqual(json.loads(self.path.read_bytes())['delegation']['mode'], 'auto')
                        self.assertEqual(self.host_path.read_bytes(), before_host)
                    set_mode('manual')
                    self.assertFalse(enabled(mode.effective))
            canonical = self.host_path.read_bytes(), self.path.read_bytes() if converted else None
            with mock.patch.dict(os.environ, {'ORCHESTRATION_HOST_CONFIG': str(external)}):
                set_mode('auto', separate=True)
                self.assertEqual(mode.effective()['delegation_mode'], 'auto')
                self.assertFalse(enabled(mode.effective))
                self.assertEqual((self.host_path.read_bytes(), self.path.read_bytes() if converted else None), canonical)

    def test_conversion_update_and_rollback_bind_both_files_and_repair_marker(self):
        start = self.host_path.read_bytes()
        preview = self.plan('convert')
        self.host_path.write_bytes(start + b'\n')
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            self.plan('convert', token=preview.token)
        self.save('convert')
        original = self.path.read_bytes()
        self.host('Current prose.\n')
        change = dict(area='reviews', value={'auto_merge': {'value': 'off', 'date': '2026-11-01'}})
        self.save('set', **change)
        self.assertIn(writer.settings.MARKER_HEADING, self.host_path.read_text())
        backup = self.backups('settings.json')[-1]
        self.assertEqual(backup.read_bytes(), original)
        target = dict(target=backup.name)
        plan = self.plan('rollback', **target)
        self.assertEqual(plan.consent, ['reviews.auto_merge'])
        with self.assertRaisesRegex(ValueError, 'separate consent required'):
            self.plan('rollback', token=plan.token, **target)
        self.assertEqual(json.loads(self.path.read_bytes())['reviews']['auto_merge']['value'], 'off')
        self.save('rollback', approvals=plan.consent, **target)
        self.assertEqual(json.loads(self.path.read_bytes())['reviews']['auto_merge']['value'], 'on')
        self.save('set', **change)
        self.save('rollback', approvals=['reviews.auto_merge'], target='host')
        self.assertEqual(self.host_path.read_text().count('## Reviews'), 1)
        self.assertTrue(self.host_path.read_text().startswith('Current prose.'))
        self.assertFalse(self.path.exists())
        for path in self.backups('settings.json') + self.backups('host.md'):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_rollback_without_a_backup_does_not_write(self):
        self.host('## Machine settings\n')
        before = self.host_path.read_bytes()
        with self.assertRaisesRegex(ValueError, '^no rollback target$'):
            self.plan('rollback')
        self.assertEqual(self.host_path.read_bytes(), before)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.backups('host.md'), [])
        self.assertEqual(self.backups('settings.json'), [])

    def test_rollback_preview_starts_with_revived_consents_and_shows_defaults_for_every_area(self):
        self.save('convert')
        self.save('set', area='reviews', value={})
        for target in (self.backups('settings.json')[-1].name, 'host'):
            with self.subTest(target=target):
                preview = self.plan('rollback', target=target)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    writer.display(preview, [])
                lines = output.getvalue().splitlines()
                self.assertTrue(lines[0].startswith('reviews.auto_merge: off -> on from '))
                self.assertNotIn('Token: ', output.getvalue())
                for area in writer.settings.AREAS:
                    self.assertEqual(any(line.startswith(area + ': ') and ' -> ' in line for line in lines),
                                     area != 'release_flow', area)
                reviews = next(line for line in lines if line.startswith('reviews: '))
                old, new = map(json.loads, reviews.removeprefix('reviews: ').split(' -> '))
                self.assertEqual(old['fix_now_cap'], 5)
                self.assertFalse(old['auto_merge'])
                self.assertTrue(new['auto_merge'])

    def test_generic_yes_cannot_enable_revoked_instruction_check(self):
        self.save('convert')
        args = dict(area='instruction_check', value={'enabled': True})
        before = self.path.read_bytes()
        plan = self.plan('set', **args)
        self.assertEqual(plan.consent, ['instruction_check.enabled'])
        with self.assertRaisesRegex(ValueError, 'separate consent required'):
            self.plan('set', token=plan.token, **args)
        self.assertEqual(self.path.read_bytes(), before)

    def test_prepare_refuses_inputs_other_than_the_ones_the_caller_read(self):
        self.save('convert')
        root = writer.dr.consent_root()
        args = dict(area='instruction_check', value={'enabled': False}, day=self.day)
        with writer.locked_root(root) as folder:
            host, raw, _ = writer.source(folder)
            plan = writer.prepare(folder, root, 'set', expected_inputs=(host, raw), **args)
            self.assertEqual((plan.old_host, plan.old_file), (host, raw))
            for stale in ((host + b'\n', raw), (host, raw + b' '), (None, raw), (host, None)):
                with self.subTest(stale=stale):
                    with self.assertRaisesRegex(writer.SettingsWriteError, 'preview stale'):
                        writer.prepare(folder, root, 'set', expected_inputs=stale, **args)

    def test_writer_diagnostics_contain_only_bounded_classes_and_fixed_recovery_guidance(self):
        for error, expected in [
            (writer.SettingsWriteError('stale'), 'preview stale'),
            (ValueError('data root changed'), 'data root moved; run again'),
            (BlockingIOError(), 'settings busy; run again'),
            (writer.settings.Refused('file'), 'settings invalid: file; run /setup doctor'),
            (writer.settings.Unsupported(), 'settings written by a newer version; update the plugin or run /setup doctor'),
            (writer.SettingsWriteError('consent'), 'separate consent required; run the preview'),
            (ValueError('not converted: heavy_jobs size'), 'not converted: heavy_jobs size'),
            (ValueError('not converted: synthetic-secret size'), None),
            (OSError('synthetic-value'), None),
        ]:
            with self.subTest(error=type(error).__name__, expected=expected):
                self.assertEqual(writer.diagnostic(error), expected)

    def test_rollback_refuses_unbounded_or_nonregular_source_without_changing_either_file(self):
        self.save('convert')
        host = self.host_path.read_bytes()
        outside = self.home / 'outside.json'
        outside.write_bytes(b'synthetic')
        self.path.unlink()
        self.path.symlink_to(outside)
        with self.assertRaisesRegex(writer.SettingsWriteError, 'settings invalid: file'):
            self.plan('rollback', target='host')
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(outside.read_bytes(), b'synthetic')
        self.path.unlink()
        large = b'x' * (writer.settings.MAX_BYTES + 1)
        self.path.write_bytes(large)
        self.path.chmod(0o600)
        with self.assertRaisesRegex(writer.SettingsWriteError, 'settings invalid: size'):
            self.plan('rollback', target='host')
        self.assertEqual(self.path.read_bytes(), large)
        self.assertEqual(self.host_path.read_bytes(), host)
        self.assertEqual(self.backups('settings.json'), [])

    def test_manual_set_preview_limits_values_and_preserves_refusal_classes(self):
        import settings_setup

        self.save('convert')
        args = ['set', 'instruction_check', '--value']
        private = {'claude': [{'name': 'EXAMPLE_OPTION', 'approved': False}]}
        self.save('set', area='delegate_environment', value=private,
                  approvals=['delegate_environment.claude.EXAMPLE_OPTION'])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(settings_setup.main(args + ['{"enabled":false}']), 0)
        self.assertIn('Proposed instruction_check:', out.getvalue())
        self.assertNotIn('EXAMPLE_OPTION', out.getvalue())
        for raw, word in [('{"enabled":true,"enabled":false}', 'repeat'), ('{"enabled":1}', 'type'),
                          ('{"synthetic-rejected-key":true}', 'unknown-key')]:
            error = io.StringIO()
            with self.subTest(word=word), contextlib.redirect_stderr(error):
                self.assertEqual(settings_setup.main(args + [raw]), 1)
                self.assertEqual(error.getvalue(), 'settings invalid: ' + word + '; run /setup doctor\n')

    def test_automatic_checks_is_off_without_its_own_approval_and_reads_only_a_valid_dated_area(self):
        self.save('convert')
        on = {'automatic': True, 'date': self.day.isoformat()}
        self.assertFalse(writer.settings.automatic_checks())
        plan = self.plan('set', area='checks', value=on)
        self.assertEqual(plan.consent, ['checks.automatic'])
        with self.assertRaisesRegex(ValueError, 'separate consent required'):
            self.plan('set', token=plan.token, area='checks', value=on)
        self.assertFalse(writer.settings.automatic_checks())
        self.save('set', area='checks', value=on, approvals=['checks.automatic'])
        self.assertTrue(writer.settings.automatic_checks())
        with self.assertRaisesRegex(writer.settings.Refused, 'required'):
            self.plan('set', area='checks', value={'automatic': True})
        self.path.write_bytes(self.path.read_bytes().replace(b'"automatic": true', b'"automatic": "yes"'))
        self.assertFalse(writer.settings.automatic_checks())

    def test_manual_set_output_cut_previews_applies_and_refuses_invalid_values(self):
        import settings_setup

        self.save('convert')
        before = self.path.read_bytes()
        command = ['set', 'output_cut', '--value']
        args = [*command, '{"enabled": true}']
        out, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(error):
            status = settings_setup.main(args)
        self.assertEqual(status, 0, error.getvalue())
        self.assertIn('Proposed output_cut:', out.getvalue())
        self.assertIn('--approve output_cut.enabled', out.getvalue())
        self.assertEqual(self.path.read_bytes(), before)

        approval = ['--approve', 'output_cut.enabled']
        args += approval
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(settings_setup.main(args), 0)
        token = out.getvalue().split('Token: ')[1].splitlines()[0]
        self.assertEqual(self.path.read_bytes(), before)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(settings_setup.main([*args, '--yes', token]), 0)
        self.assertEqual(writer.settings.load(canonical_only=True).data['output_cut'], {'enabled': True})

        before = self.path.read_bytes()
        backups = self.backups('settings.json')
        for raw, word in [('{"enabled": "yes"}', 'type'), ('{"unknown": true}', 'unknown-key')]:
            error = io.StringIO()
            with self.subTest(word=word), contextlib.redirect_stderr(error):
                self.assertEqual(settings_setup.main([*command, raw, *approval, '--yes', token]), 1)
                self.assertEqual(error.getvalue(), 'settings invalid: ' + word + '; run /setup doctor\n')
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(self.backups('settings.json'), backups)

    def test_heavy_limit_and_command_cli_preserves_siblings_and_feature_consents(self):
        import settings_setup

        self.save('convert')
        initial = {'limits': {'memory_gb': 6}, 'gate': {'enabled': False},
                   'load_guard': {'enabled': True, 'limit': 18}}
        self.save('set', area='heavy_jobs', value=initial, approvals=['heavy_jobs.load_guard.enabled'])
        for field, value in [('limits', {'load': 18}), ('gate.commands', [['synthetic', 'work']]),
                             ('load_guard', {'minutes': 4})]:
            args = ['set', 'heavy_jobs.' + field, '--value', json.dumps(value)]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(settings_setup.main(args), 0)
                token = out.getvalue().split('Token: ')[1].splitlines()[0]
                self.assertEqual(settings_setup.main(['apply', *args, '--yes', token]), 0)
        actual = json.loads(self.path.read_bytes())['heavy_jobs']
        self.assertEqual(actual, {'limits': {'memory_gb': 6, 'load': 18},
                                  'gate': {'enabled': False, 'commands': [['synthetic', 'work']]},
                                  'load_guard': {'enabled': True, 'limit': 18, 'minutes': 4}})
        before = self.path.read_bytes()
        for field, value in [('heavy_jobs', {'gate': {'enabled': True}}), ('heavy_jobs.gate.enabled', True),
                             ('heavy_jobs.limits', {'load': 999}), ('heavy_jobs.gate.commands', [42]),
                             ('heavy_jobs.load_guard', {'enabled': True}), ('heavy_jobs.load_guard', {'minutes': 0})]:
            with self.subTest(field=field), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(settings_setup.main(['set', field, '--value', json.dumps(value)]), 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_legacy_codex_home_permission_needs_its_own_confirmation(self):
        self.save('convert')
        args = dict(area='delegate_environment', value={'codex_home_row': True})
        preview = self.plan('set', **args)
        self.assertEqual(preview.consent, ['delegate_environment.codex_home_row'])
        with self.assertRaisesRegex(ValueError, 'separate consent required'):
            self.plan('set', token=preview.token, **args)
        self.assertNotIn('delegate_environment', json.loads(self.path.read_bytes()))
        self.save('set', approvals=preview.consent, **args)

    def test_host_rollback_preserves_marker_position_and_current_prose_bytes(self):
        self.save('convert')
        initial = self.host_path.read_bytes()
        self.host_path.write_bytes(initial + b'## More instructions\r\nKeep these bytes.\r\n'
                                   b'## Reviews\r\n- Fix-now cap: 3\r\n')
        self.save('rollback', target='host')
        self.assertEqual(self.host_path.read_bytes(),
                         b'# Personal instructions\nKeep this.\n\n## Reviews\n- Auto-merge: on (2026-11-01)\n'
                         b'## More instructions\r\nKeep these bytes.\r\n')

    def test_default_host_target_survives_interrupted_rollback_after_marker_loss(self):
        self.save('convert')
        target = self.backups('host.md')[0].name
        self.host('Current prose only.\n')
        preview = self.plan('rollback', target='host')
        write = writer.dr.atomic_write

        def stop_at_host(folder, name, raw):
            if name == 'host.md':
                raise RuntimeError('stop before host rename')
            write(folder, name, raw)

        with mock.patch.object(writer.dr, 'atomic_write', side_effect=stop_at_host), self.assertRaises(RuntimeError):
            self.plan('rollback', token=preview.token, target='host')
        self.assertEqual(len(self.backups('host.md')), 2)
        retry = self.plan('rollback', target='host')
        self.assertEqual(retry.token, preview.token)
        self.assertEqual(retry.target, target)
        self.save('rollback', target='host')
        self.assertIn('## Reviews', self.host_path.read_text())

    def test_rollback_can_recover_a_backup_created_before_conversion_references(self):
        self.save('convert')
        original = self.backups('host.md')[0].name
        (self.root / writer.BACKUPS / 'conversion-host').unlink()
        self.assertEqual(self.plan('rollback', target='host').target, original)

    def test_valid_backup_can_recover_a_mode_refused_file_with_identical_bytes(self):
        self.save('convert')
        self.save('set', area='reviews', value={'fix_now_cap': 3})
        target = self.backups('settings.json')[-1]
        self.path.write_bytes(target.read_bytes())
        self.path.chmod(0o640)
        self.assertFalse(writer.settings.auto_merge())
        with self.assertRaisesRegex(ValueError, 'settings invalid: file'):
            self.plan('set', area='reviews', value={})
        preview = self.plan('rollback', target=target.name)
        self.assertIn('reviews.auto_merge', preview.consent)
        self.assertIn('project_progress.enabled', preview.consent)
        self.save('rollback', target=target.name, approvals=preview.consent)
        self.assertTrue(writer.settings.auto_merge())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_explicit_host_backup_from_an_earlier_rollback_restores_its_sections(self):
        self.save('convert')
        self.host_path.write_bytes(self.host_path.read_bytes() + b'## Reviews\n- Fix-now cap: 7\n')
        self.save('rollback', target='host')
        earlier = self.backups('host.md')[-1]
        self.assertIn(writer.settings.MARKER_HEADING, earlier.read_text())
        self.save('convert')
        self.save('rollback', target=earlier.name)
        self.assertFalse(self.path.exists())
        self.assertEqual(writer.settings.fix_now_cap(), 7)
        self.assertFalse(writer.settings.auto_merge())

    def test_host_rollback_refuses_prose_in_a_stale_section(self):
        self.save('convert')
        self.host_path.write_bytes(self.host_path.read_bytes() +
                                   b'## Heavy jobs\n- Load limit: 20\nWait for the inventory report.\n')
        before = self.host_path.read_bytes(), self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'not converted: heavy_jobs ambiguous'):
            self.plan('rollback', target='host')
        self.assertEqual((self.host_path.read_bytes(), self.path.read_bytes()), before)

    def test_crash_before_and_after_each_conversion_rename(self):
        initial = self.host_path.read_bytes()
        original_write = writer.dr.atomic_write
        for stop in ('backup', 'conversion-host', 'host.md', 'settings.json'):
            for after in (False, True):
                remove_marker_cases = (False, True) if stop == 'settings.json' and after else (False,)
                for remove_marker in remove_marker_cases:
                    with self.subTest(stop=stop, after=after, remove_marker=remove_marker):
                        self.host_path.write_bytes(initial)
                        self.path.unlink(missing_ok=True)
                        preview = self.plan('convert')
                        backups = set(self.backups('host.md'))
                        reference = self.root / writer.BACKUPS / 'conversion-host'
                        previous = reference.read_bytes() if reference.exists() else None

                        def crash(folder, name, raw):
                            match = name == stop or (stop == 'backup' and name.endswith('-host.md'))
                            if match and not after:
                                raise RuntimeError('power loss')
                            original_write(folder, name, raw)
                            if match and after:
                                raise RuntimeError('power loss')

                        with mock.patch.object(writer.dr, 'atomic_write', side_effect=crash), \
                                self.assertRaisesRegex(RuntimeError, '^power loss$'):
                            self.plan('convert', token=preview.token)
                        host_published = stop == 'settings.json' or (stop == 'host.md' and after)
                        file_published = stop == 'settings.json' and after
                        self.assertEqual(self.host_path.read_bytes(), preview.host if host_published else initial)
                        self.assertEqual(self.path.read_bytes() if self.path.exists() else None,
                                         preview.file if file_published else None)
                        new_backups = set(self.backups('host.md')) - backups
                        self.assertEqual([path.read_bytes() for path in new_backups],
                                         [] if stop == 'backup' and not after else [initial])
                        reference_published = stop in ('host.md', 'settings.json') or (
                            stop == 'conversion-host' and after)
                        expected_reference = next(iter(new_backups)).name.encode() if reference_published else previous
                        self.assertEqual(reference.read_bytes() if reference.exists() else None, expected_reference)
                        if not host_published:
                            self.assertTrue(writer.settings.auto_merge(today=self.day))
                            self.save('convert')
                        elif not file_published:
                            snap = writer.settings.load(canonical_only=True)
                            self.assertTrue(all(snap.state(area) == 'missing' for area in writer.settings.AREAS))
                            self.assertFalse(writer.settings.auto_merge(snap, today=self.day))
                        if remove_marker:
                            self.host('User prose.\n')
                        self.save('set', area='reviews', value={'auto_merge': {'value': 'off', 'date': '2026-11-01'}})
                        self.assertTrue(writer.settings.has_marker(self.host_path.read_text()))
                        self.path.unlink()
                        self.assertFalse(writer.settings.auto_merge(today=self.day))

    def assert_crash_boundaries(self, operation, args, approvals=()):
        old_host = self.host_path.read_bytes()
        old_settings = self.path.read_bytes()
        preview = self.plan(operation, **args)
        self.assertNotEqual(preview.host, old_host)
        self.assertNotEqual(preview.file, old_settings)
        replace, unlink = os.replace, os.unlink
        for stop in ('host.md', 'settings.json'):
            for after in (False, True):
                with self.subTest(operation=operation, stop=stop, after=after):
                    self.host_path.write_bytes(old_host)
                    self.path.write_bytes(old_settings)
                    self.path.chmod(0o600)

                    def interrupt(name, call, *pos, **kw):
                        if name == stop and not after:
                            raise RuntimeError('interrupted publication')
                        result = call(*pos, **kw)
                        if name == stop and after:
                            raise RuntimeError('interrupted publication')
                        return result

                    def on_replace(src, dst, **kw):
                        return interrupt(dst, replace, src, dst, **kw)

                    def on_unlink(name, **kw):
                        return interrupt(name, unlink, name, **kw)

                    with mock.patch.object(os, 'replace', side_effect=on_replace), \
                            mock.patch.object(os, 'unlink', side_effect=on_unlink), \
                            self.assertRaisesRegex(RuntimeError, 'interrupted publication'):
                        self.plan(operation, token=preview.token, approvals=approvals, **args)
                    host_published = stop == 'settings.json' or after
                    settings_published = stop == 'settings.json' and after
                    self.assertEqual(self.host_path.read_bytes(), preview.host if host_published else old_host)
                    saved = self.path.read_bytes() if self.path.exists() else None
                    self.assertEqual(saved, preview.file if settings_published else old_settings)
                    snapshot = writer.settings.load(canonical_only=True)
                    self.assertEqual(writer.settings.auto_merge(snapshot), settings_published)

    def test_update_crash_boundaries_with_marker_repair(self):
        self.save('convert')
        self.save('set', area='reviews', value={})
        self.host('Current prose.\n')
        self.assert_crash_boundaries('set', {'area': 'reviews', 'value': {
            'auto_merge': {'value': 'on', 'date': '2026-11-01'}}}, ['reviews.auto_merge'])

    def test_settings_rollback_crash_boundaries_with_marker_repair(self):
        self.save('convert')
        self.save('set', area='reviews', value={})
        target = self.backups('settings.json')[-1].name
        self.host('Current prose.\n')
        self.assert_crash_boundaries('rollback', {'target': target}, ['reviews.auto_merge'])

    def test_host_rollback_crash_boundaries_keep_old_consent_until_settings_removed(self):
        self.save('convert')
        self.save('set', area='reviews', value={})
        self.assert_crash_boundaries('rollback', {'target': 'host'}, ['reviews.auto_merge'])

    def test_apply_returns_stale_when_conversion_or_rollback_changes_the_source_state(self):
        conversion = self.plan('convert')
        self.save('convert')
        converted = self.host_path.read_bytes(), self.path.read_bytes()
        with self.assertRaisesRegex(writer.SettingsWriteError, '^preview stale$'):
            self.plan('convert', token=conversion.token)
        self.assertEqual((self.host_path.read_bytes(), self.path.read_bytes()), converted)
        args = dict(area='reviews', value={'fix_now_cap': 2})
        change = self.plan('set', **args)
        self.save('rollback', target='host')
        restored = self.host_path.read_bytes()
        with self.assertRaisesRegex(writer.SettingsWriteError, '^preview stale$'):
            self.plan('set', token=change.token, **args)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.host_path.read_bytes(), restored)

    def test_apply_refuses_byte_drift_in_inputs_other_outputs_and_rollback_target(self):
        self.save('convert')
        self.save('set', area='reviews', value={'fix_now_cap': 8})
        args = dict(area='reviews', value={'fix_now_cap': 9})
        preview = self.plan('set', **args)
        original = self.path.read_bytes()
        self.path.write_bytes(original + b' ')
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            self.plan('set', token=preview.token, **args)
        self.assertEqual(self.path.read_bytes(), original + b' ')

        preview = self.plan('set', **args)
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            self.plan('set', token=preview.token, area='reviews', value={'fix_now_cap': 10})
        self.host_path.write_bytes(self.host_path.read_bytes() + b'After the preview.\n')
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            self.plan('set', token=preview.token, **args)
        target = self.backups('settings.json')[-1]
        preview = self.plan('rollback', target=target.name)
        target.write_bytes(target.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            self.plan('rollback', token=preview.token, approvals=preview.consent, target=target.name)
        self.assertEqual(self.path.read_bytes(), original + b' ')

    def test_update_keeps_five_settings_backups_and_the_conversion_backup(self):
        self.save('convert')
        for cap in range(7):
            self.save('set', area='reviews', value={'fix_now_cap': cap})
        kept = self.backups('settings.json')
        self.assertEqual([json.loads(path.read_bytes())['reviews']['fix_now_cap'] for path in kept], list(range(1, 6)))
        self.assertEqual(len(self.backups('host.md')), 1)
        self.assertEqual((self.root / writer.BACKUPS).stat().st_mode & 0o777, 0o700)
        self.assertTrue(all(path.stat().st_mode & 0o777 == 0o600 for path in kept))

    def test_update_keeps_five_backups_when_a_descriptor_caches_its_listing(self):
        real, seen, close = os.listdir, {}, os.close

        def cached(path='.'):
            return real(path) if not isinstance(path, int) else seen.setdefault(path, real(path))

        def forget(fd):
            seen.pop(fd, None)
            close(fd)

        self.save('convert')
        with mock.patch.object(writer.os, 'listdir', cached), mock.patch.object(writer.os, 'close', forget):
            for cap in range(7):
                self.save('set', area='reviews', value={'fix_now_cap': cap})
        self.assertEqual(len(self.backups('settings.json')), 5)

    def test_ordinary_routing_discards_captured_out_after_real_rebind(self):
        import copy
        import quota_probe as qp
        import decision_matrix as dm
        from tests.test_settings_states import QUOTA

        self.save('convert')
        value = copy.deepcopy(QUOTA)
        self.save('set', area='quota_probe', value=value, approvals=['quota_probe.enabled'])
        moment = qp.now()
        entry = {'measured': qp.stamp(moment), 'source': 'claude-usage',
                 'groups': [qp.group('week-all', 'weekly', .01, qp.stamp(moment + qp.timedelta(days=1)))]}
        with qp.state_folder(create=True, writer=True) as folder:
            qp.write_json(folder, 'quota.json', {'claude': {'claudealt': entry}})
            qp.write_json(folder, 'backoff.json', {'claude': {'claudealt': {
                'error': '', 'retry_after': qp.stamp(moment + qp.timedelta(minutes=30))}}})
        rebound = copy.deepcopy(value)
        rebound['claude_configs'][0]['folder'] = '/opt/synthetic/new'
        read_cache = qp.read_cache

        def after_capture(*args, **kwargs):
            captured = read_cache(*args, **kwargs)
            self.save('set', area='quota_probe', value=rebound)
            return captured

        with mock.patch.object(writer.settings, '_TEST_JSON_PATH', True):
            self.assertEqual(qp.quota_state(dm.quota_lines(dm.host_text()), 'claude'), 'out')
            with mock.patch.object(qp, 'read_cache', side_effect=after_capture):
                self.assertEqual(qp.quota_state(dm.quota_lines(dm.host_text()), 'claude'), 'unknown')
        with qp.state_folder(read_only=True) as folder:
            for name in ('backoff.json', 'quota.json'):
                self.assertEqual(qp.read_json(folder, name), {})

    def test_both_rollback_targets_remove_rebound_quota_rows_before_publication(self):
        import quota_probe as qp
        from tests.test_settings_states import DIGEST, PROGRAM

        self.host('## Quota probe\n- Quota probe: on\n- Date: 2026-11-01\n- Agents: claude\n'
                  f'- Executable claude: {PROGRAM}\n- Resolved claude: {PROGRAM}\n'
                  f'- Resolved digest claude: {DIGEST}\n- Claude config: claudealt: /opt/synthetic/old\n'
                  '- Claude config: claudeother: /opt/synthetic/other\n')
        self.save('convert')
        changed = json.loads(self.path.read_bytes())['quota_probe']
        changed['claude_configs'][0]['folder'] = '/opt/synthetic/new'
        real_publish = writer.publish

        def assert_cache_then_publish(folder, plan):
            with qp.state_folder(read_only=True) as state:
                for name in ('quota.json', 'backoff.json'):
                    self.assertEqual(qp.read_json(state, name), {'claude': {'claudeother': {'kept': True}}})
            with self.assertRaises(BlockingIOError), qp.state_folder():
                self.fail('quota lock released before publication')
            real_publish(folder, plan)

        for target in ('settings', 'host'):
            with self.subTest(target=target):
                self.save('set', area='quota_probe', value=changed)
                backup = self.backups('settings.json')[-1].name if target == 'settings' else 'host'
                with qp.state_folder(create=True, writer=True) as state:
                    for name in ('quota.json', 'backoff.json'):
                        qp.write_json(state, name, {'claude': {'claudealt': {'stale': True},
                                                             'claudeother': {'kept': True}}})
                with mock.patch.object(writer, 'publish', side_effect=assert_cache_then_publish):
                    self.save('rollback', target=backup)
                current = writer.settings.quota_probe(writer.settings.load(canonical_only=True))
                self.assertEqual(current['claude']['configs']['claudealt'], '/opt/synthetic/old')

    def test_inflight_result_cannot_publish_for_rebound_install(self):
        import copy
        import quota_probe as qp
        from tests.test_settings_states import QUOTA

        self.save('convert')
        value = copy.deepcopy(QUOTA)
        self.save('set', area='quota_probe', value=value, approvals=['quota_probe.enabled'])
        value['claude_configs'][0]['folder'] = '/opt/synthetic/new'

        def rebind(*args):
            self.save('set', area='quota_probe', value=value)
            return b''

        with mock.patch.object(writer.settings, '_TEST_JSON_PATH', True), \
                mock.patch.object(qp, 'command', side_effect=rebind) as command, \
                mock.patch.object(qp, 'parse', return_value=[]):
            self.assertIn(': off;', qp.read_family('claude')[0])
            command.assert_called_once()
        with qp.state_folder(read_only=True) as folder:
            self.assertEqual(qp.read_cache(folder), {})
            try:
                remaining = qp.read_json(folder, 'backoff.json')
            except FileNotFoundError:
                remaining = {}
            self.assertFalse(remaining.get('claude', {}).get('claudealt'))

    def test_quota_freshness_uses_apply_microseconds_and_ignores_stale_host(self):
        import copy
        import quota_probe as qp
        from tests.test_settings_states import QUOTA

        def cache_reading(measured, current):
            entry = {'measured': qp.stamp(measured), 'source': 'claude-usage',
                     'groups': [qp.group('week-all', 'weekly', .01, qp.stamp(current + qp.timedelta(days=1)))]}
            with qp.state_folder(create=True, writer=True) as folder:
                qp.write_json(folder, 'quota.json', {'claude': {'claudealt': entry}})
                qp.write_json(folder, 'backoff.json', {'claude': {'claudealt': {
                    'error': '', 'retry_after': qp.stamp(current + qp.timedelta(minutes=15))}}})

        def assert_fallback(expected, changed, measured, current):
            with mock.patch.object(writer.settings, '_TEST_JSON_PATH', True), \
                    mock.patch.object(qp, 'checked_executable', return_value=['/synthetic/claude']):
                evidence = qp.live_evidence(current)
                self.assertEqual(evidence['config_changed'], changed)
                self.assertEqual(evidence['cache']['claude']['claudealt']['measured'], qp.stamp(measured))
                self.assertEqual(qp.live_out(evidence, 'claude'), expected)

        self.save('convert')
        previous_apply = qp.timestamp('2026-12-01T00:08:58.000000Z')
        value = copy.deepcopy(QUOTA)
        with mock.patch.object(writer, 'now', return_value=previous_apply):
            self.save('set', area='quota_probe', value=value, approvals=['quota_probe.enabled'])

        # Change only the floor, so apply leaves the install's cached reading in place.
        applied = qp.timestamp('2026-12-01T00:10:00.800000Z')
        for label, lead in (('while waiting', qp.timedelta(seconds=1, microseconds=800000)),
                            ('same second', qp.timedelta(microseconds=500000))):
            opened = applied - qp.timedelta(seconds=3)
            measured = applied - lead
            current = applied + qp.timedelta(seconds=1)
            value['weekly_floors']['claude/claudealt'] += 1
            with mock.patch.object(writer, 'now', return_value=opened):
                preview = self.plan('set', area='quota_probe', value=value)
            cache_reading(measured, current)
            assert_fallback(True, previous_apply, measured, current)
            with mock.patch.object(writer, 'now', return_value=applied):
                self.plan('set', token=preview.token, area='quota_probe', value=value)
            with self.subTest(reading=label):
                assert_fallback(False, applied, measured, current)
            previous_apply = applied
            applied += qp.timedelta(minutes=1)

        self.host_path.write_bytes(self.host_path.read_bytes() + b'\n## Quota probe\n- Quota probe: off\n')
        self.save('set', area='reviews', value={'rework_limit': 3})
        for micros, expected in ((800000, False), (800001, True)):
            with self.subTest(microsecond=micros):
                measured = previous_apply.replace(microsecond=micros)
                cache_reading(measured, current)
                assert_fallback(expected, previous_apply, measured, current)

    def test_declined_mode_write_refuses_concurrent_edit_conversion_and_busy_root(self):
        import contextlib
        import fcntl
        import io
        import mode

        changes = {'delegation_mode': 'manual'}
        def preview():
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                mode.canonical_change(self.root, changes, False, None)
            return output.getvalue().split('Token: ')[1].splitlines()[0]

        token = preview()
        # The concurrent edit is personal prose; appended at the end it would fall inside `## Reviews`, which
        # conversion then refuses as ambiguous.
        self.host_path.write_bytes(self.host_path.read_bytes().replace(b'Keep this.\n', b'Keep this.\nAdditional prose.\n'))
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            mode.canonical_change(self.root, changes, True, token)
        token = preview()
        with writer.dr.root_folder() as folder:
            fcntl.flock(folder, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                mode.canonical_change(self.root, changes, True, token)
        self.save('convert')
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            mode.canonical_change(self.root, changes, True, token)
        self.assertTrue(writer.settings.has_marker(self.host_path.read_text()))

    def test_feature_writer_binds_unrelated_edits_and_updates_only_its_area(self):
        import project_progress

        self.save('convert')
        preview = project_progress.configure('off', dry_run=True)
        token = preview.split('Token: ')[1]
        self.save('set', area='reviews', value={'fix_now_cap': 1001})
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            project_progress.configure('off', yes=True, token=token)
        token = project_progress.configure('off', dry_run=True).split('Token: ')[1]
        project_progress.configure('off', yes=True, token=token)
        values = json.loads(self.path.read_bytes())
        self.assertEqual(values['reviews']['fix_now_cap'], 1001)
        self.assertFalse(values['project_progress']['enabled'])
        self.assertNotIn('## Project progress', self.host_path.read_text())

    def test_compound_feature_preview_preserves_sibling_keys_and_refuses_drift(self):
        import compact_stop_setup
        import heavy_gate_setup

        self.save('convert')
        self.save('set', area='heavy_jobs', value={'limits': {'load': 21}})
        update = writer.feature_preview(self.root, 'heavy_jobs', heavy_gate_setup.area_edit(True))
        self.save('set', area='reviews', value={'fix_now_cap': 6})
        with writer.locked_root(self.root) as folder, self.assertRaisesRegex(ValueError, 'preview stale'):
            writer.feature_apply(folder, self.root, 'heavy_jobs', heavy_gate_setup.area_edit(True),
                                 update.token, ['heavy_jobs.gate.enabled'])
        self.assertEqual(json.loads(self.path.read_bytes())['heavy_jobs'], {'limits': {'load': 21}})
        self.save('set', area='compaction_stop', value={'nudge_bands': [75, 90]})
        update = writer.feature_preview(self.root, 'compaction_stop', compact_stop_setup.area_edit(50000))
        self.assertEqual(update.after['compaction_stop'], {'enabled': True, 'limit_bytes': 50000,
                                                         'nudge_bands': [75, 90]})

    def test_default_yes_saves_auto_merge_and_fallback_in_one_approved_write(self):
        self.host('# Personal instructions\n')
        self.save('convert')
        grants = ['reviews.auto_merge', 'reviews.same_family_security_fallback']
        value = {'rework_limit': 3, 'auto_merge': {'value': 'on', 'date': '2026-11-30'},
                 'same_family_security_fallback': {'value': 'yes', 'date': '2026-11-30'}}
        before = self.path.read_bytes()
        plan = self.plan('set', area='reviews', value=value)
        self.assertEqual(sorted(plan.consent), grants)
        for approvals in ((), grants[:1], grants[1:]):  # a preview, a no or a partial yes saves nothing
            with self.subTest(approvals=approvals), self.assertRaisesRegex(ValueError, 'separate consent required'):
                self.plan('set', token=plan.token, approvals=approvals, area='reviews', value=value)
            self.assertEqual(self.path.read_bytes(), before)
        self.save('set', approvals=grants, area='reviews', value=value)
        self.assertEqual(json.loads(self.path.read_bytes())['reviews'], value)
