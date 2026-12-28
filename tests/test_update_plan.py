"""The update plan reads fixture listings; it runs no host command."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('update_plan', ROOT / 'skills/update/scripts/update_plan.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

RELEASE, DEV = 'finolabs-vibecode@finolabs', 'finolabs-vibecode@finolabs-vibecode'
GIT = 'https://github.com/%s.git'


class UpdatePlanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()

    def save(self, name, value):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return str(path)

    def plugins(self, host, *found):
        """found: identifier, or (identifier, scope, project, version)"""
        found = [(f, 'user', None, '0.3.6') if isinstance(f, str) else f for f in found]
        if host == 'codex':
            return self.save('plugins.json', {'installed': [{'pluginId': i, 'version': v} for i, _, _, v in found]})
        return self.save('plugins.json', [{'id': 'other@x', 'scope': 'synced'}] + [
            {'id': i, 'scope': s, 'version': v, **({'projectPath': w} if w else {})} for i, s, w, v in found])

    def catalogs(self, host, name='finolabs', source=None, entry=None, extra=()):
        """Register one catalog whose folder holds `entry` as the plugin's source."""
        folder = self.dir / name
        repo = 'finolabs/plugins' if name == 'finolabs' else 'finolabs/vibecode'
        file = '.claude-plugin' if host == 'claude' else '.agents/plugins'
        entries = entry if isinstance(entry, list) else [{'name': 'finolabs-vibecode', 'source': entry}]
        self.save(f'{name}/{file}/marketplace.json', {'name': name, 'plugins': entries})
        if host == 'claude':
            row = {'name': name, 'installLocation': str(folder), **(source or {'source': 'github', 'repo': repo})}
            return self.save('catalogs.json', [row, *extra])
        row = {'name': name, 'root': str(folder),
               'marketplaceSource': source or {'sourceType': 'git', 'source': GIT % repo}}
        return self.save('catalogs.json', {'marketplaces': [row, *extra]})

    def call(self, step, host, target, plugins=None, catalogs=None, now=None):
        """Without `now` the listing is the same before and after."""
        out = io.StringIO()
        args = [step, '--host', host, '--target', target]
        now = now or {'ready': catalogs, 'installed': plugins, 'done': plugins}.get(step)
        args += ['--now', now] if now else []
        args += ['--plugins', plugins] if plugins else []
        args += ['--catalogs', catalogs] if catalogs else []
        with contextlib.redirect_stdout(out):
            code = p.main(args)
        self.assertEqual(code, 1 if out.getvalue().startswith('refused: ') else 0)
        return out.getvalue().splitlines()

    def refused(self, *args, says=''):
        lines = self.call(*args)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith('refused: '), lines)
        self.assertIn(says, lines[0])

    def runs(self, *args):
        return [line[5:] for line in self.call(*args) if line.startswith('run: ')]

    def test_a_step_that_checks_the_new_listing_names_a_missing_now_option(self):
        catalog = self.catalogs('claude')
        installed = self.plugins('claude', RELEASE)
        for step, option, path in (('ready', '--catalogs', catalog),
                                   ('installed', '--plugins', installed), ('done', '--plugins', installed)):
            with self.subTest(step=step), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(p.main([step, '--host', 'claude', '--target', '0.3.7', option, path]), 1)
                self.assertEqual(out.getvalue(), f'refused: {step} requires --now\n')

    def test_a_release_is_updated_in_place(self):
        self.assertEqual(self.runs('plan', 'claude', '0.3.7', self.plugins('claude', RELEASE), self.catalogs('claude')),
                         ['claude plugin marketplace update finolabs', f'claude plugin update {RELEASE} --scope user'])
        self.assertEqual(self.runs('plan', 'codex', '0.3.7', self.plugins('codex', RELEASE), self.catalogs('codex')),
                         ['codex plugin marketplace upgrade finolabs', f'codex plugin add {RELEASE}'])

    def test_claude_project_pointing_to_default_config_is_skipped(self):
        home = self.dir / 'home'
        alias = self.dir / 'project'
        (home / '.claude').mkdir(parents=True)
        alias.mkdir()
        (alias / '.claude').symlink_to(home / '.claude', target_is_directory=True)
        skipped = [(DEV, 'project', str(path), '0.3.6-dev') for path in (home, alias)]
        catalogs = self.catalogs('claude')
        with mock.patch.object(p.Path, 'home', return_value=home):
            before = self.plugins('claude', *skipped, DEV)
            lines = self.call('plan', 'claude', '0.3.7', before, catalogs)
            notes = [line for line in lines if line.startswith('note:')]
            self.assertEqual(len(notes), 1)
            self.assertIn('default Claude Code install', notes[0])
            self.assertFalse(any('--scope project' in line for line in lines))
            self.assertIn(f'run: claude plugin install {RELEASE} --scope user', lines)
            self.assertIn(f'run: claude plugin uninstall {DEV} --scope user', lines)
            after = self.save('now.json', json.loads(Path(self.plugins(
                'claude', *skipped, (RELEASE, 'user', None, '0.3.7'))).read_text()))
            before = self.plugins('claude', *skipped, DEV)
            for step in ('installed', 'done'):
                self.assertEqual(self.call(step, 'claude', '0.3.7', before, now=after), [f'ok: {RELEASE} 0.3.7'])
            only_skipped = self.plugins('claude', *skipped)
            self.assertEqual(self.call('plan', 'claude', '0.3.7', only_skipped, catalogs), notes)

    def test_a_development_install_is_switched_whatever_its_own_source(self):
        local = {'name': 'finolabs-vibecode', 'source': 'directory', 'path': '/x', 'installLocation': '/x'}
        self.assertEqual(
            self.runs('plan', 'claude', '0.3.7', self.plugins('claude', DEV), self.catalogs('claude', extra=[local])),
            ['claude plugin marketplace update finolabs', f'claude plugin install {RELEASE} --scope user',
             f'claude plugin uninstall {DEV} --scope user'])
        empty = self.save('catalogs.json', {'marketplaces': []})
        self.assertEqual(self.runs('plan', 'codex', '0.3.7', self.plugins('codex', DEV), empty),
                         ['codex plugin marketplace add finolabs/plugins', f'codex plugin add {RELEASE}',
                          f'codex plugin remove {DEV}'])

    def test_each_scope_and_project_gets_the_wanted_copy_once(self):
        found = self.plugins('claude', RELEASE, DEV, (DEV, 'project', '/a b', '1'), (RELEASE, 'local', '/c', '1'))
        self.assertEqual(self.runs('plan', 'claude', '0.3.7', found, self.catalogs('claude'))[1:], [
            f'cd /c && claude plugin update {RELEASE} --scope local',
            f"cd '/a b' && claude plugin install {RELEASE} --scope project",
            f'claude plugin update {RELEASE} --scope user',
            f"cd '/a b' && claude plugin uninstall {DEV} --scope project",
            f'claude plugin uninstall {DEV} --scope user'])
        lines = self.call('plan', 'claude', '0.3.7', found, str(self.dir / 'catalogs.json'))
        self.assertLess(max(i for i, line in enumerate(lines) if ' update ' in line or ' install ' in line),
                        lines.index('check: update_plan.py installed'))
        self.assertGreater(min(i for i, line in enumerate(lines) if ' uninstall ' in line),
                           lines.index('check: update_plan.py installed'))
        self.assertEqual(sum('team shares' in line for line in
                             self.call('plan', 'claude', '0.3.7', found, str(self.dir / 'catalogs.json'))), 1)

    def test_the_development_build_only_when_named(self):
        self.assertEqual(
            self.runs('plan', 'codex', 'dev', self.plugins('codex', RELEASE), self.catalogs('codex', 'finolabs-vibecode')),
            ['codex plugin marketplace upgrade finolabs-vibecode', f'codex plugin add {DEV}', f'codex plugin remove {RELEASE}'])
        folder = str(self.dir / 'finolabs-vibecode')
        for host, source in (('claude', {'source': 'directory', 'path': folder}),
                             ('codex', {'sourceType': 'local', 'source': folder})):
            with self.subTest(host=host):
                lines = self.call('plan', host, 'dev', self.plugins(host, DEV),
                                  self.catalogs(host, 'finolabs-vibecode', source))
                self.assertIn(folder, lines[0])
                self.assertTrue(lines[0].startswith('local: '))
                self.assertFalse([line for line in lines if 'marketplace' in line])

    def test_antigravity_installs_the_tag_or_the_default_branch(self):
        self.assertEqual(self.runs('plan', 'antigravity', '0.3.7'),
                         ['agy plugin install https://github.com/finolabs/vibecode/tree/v0.3.7'])
        self.assertEqual(self.runs('plan', 'antigravity', 'dev'),
                         ['agy plugin install https://github.com/finolabs/vibecode'])
        self.assertEqual(self.call('plan', 'antigravity', '0.3.7')[1],
                         'check: `agy plugin list` shows finolabs-vibecode at exactly 0.3.7')
        self.refused('done', 'antigravity', '0.3.7')

    def test_a_catalog_from_another_source_is_refused(self):
        folder = str(self.dir / 'finolabs')
        bad = {'claude': [{'source': 'github', 'repo': 'other/plugins'},
                          {'source': 'github', 'repo': 'finolabs/plugins', 'ref': 'x'},
                          {'source': 'git', 'url': 'https://github.com.evil.example/finolabs/plugins'},
                          {'source': 'directory', 'path': folder}],
               'codex': [{'sourceType': 'git', 'source': GIT % 'other/plugins'},
                         {'sourceType': 'git', 'source': GIT % 'finolabs/plugins', 'ref': 'x'},
                         {'sourceType': 'local', 'source': folder}]}
        for host, sources in bad.items():
            for source in sources:
                with self.subTest(host=host, source=source):
                    listed = self.catalogs(host, source=source)
                    self.refused('plan', host, '0.3.7', self.plugins(host, DEV), listed, says='does not come from')
                    self.refused('ready', host, '0.3.7', None, listed, says='does not come from')

    def test_ready_accepts_only_the_exact_entry(self):
        good = {'claude': {'source': 'github', 'repo': 'finolabs/vibecode', 'ref': 'v0.3.7'},
                'codex': {'source': 'url', 'url': GIT % 'finolabs/vibecode', 'ref': 'v0.3.7'}}
        for host, entry in good.items():
            with self.subTest(host=host):
                self.assertEqual(self.call('ready', host, '0.3.7', None, self.catalogs(host, entry=entry)),
                                 ['ok: the catalog delivers 0.3.7'])
                self.refused('ready', host, '0.3.8', None, self.catalogs(host, entry=entry), says='not moved to 0.3.8')
                named = {'name': 'finolabs-vibecode', 'source': entry}
                for bad in ({**entry, 'sha': 'a' * 40}, {**entry, 'path': 'x'}, {**entry, 'ref': 'main'},
                            {key: value for key, value in entry.items() if key != 'ref'},
                            {**entry, 'repo': 'other/vibecode', 'url': GIT % 'other/vibecode'}, './', None, [], [named, named]):
                    self.refused('ready', host, '0.3.7', None, self.catalogs(host, entry=bad))

    def test_ready_for_the_development_build_accepts_only_the_catalogs_own_folder(self):
        good = {'claude': './', 'codex': {'source': 'local', 'path': './'}}
        for host, entry in good.items():
            with self.subTest(host=host):
                file = '.claude-plugin' if host == 'claude' else '.agents/plugins'
                shipped = json.loads((ROOT / file / 'marketplace.json').read_text())['plugins'][0]['source']
                self.assertEqual(shipped, entry)
                listed = self.catalogs(host, 'finolabs-vibecode', entry=entry)
                self.assertEqual(self.call('ready', host, 'dev', None, listed), ['ok: the catalog delivers dev'])
                for bad in ('./other', {'source': 'local', 'path': '../x'},
                            {'source': 'github', 'repo': 'finolabs/vibecode'}):
                    self.refused('ready', host, 'dev', None, self.catalogs(host, 'finolabs-vibecode', entry=bad))

    def test_ready_refuses_a_source_the_user_did_not_see(self):
        for host, entry in (('claude', './'), ('codex', {'source': 'local', 'path': './'})):
            folder = str(self.dir / 'finolabs-vibecode')
            local = ({'source': 'directory', 'path': folder} if host == 'claude'
                     else {'sourceType': 'local', 'source': folder})
            official = json.loads(Path(self.catalogs(host, 'finolabs-vibecode', entry=entry)).read_text())
            checkout = self.catalogs(host, 'finolabs-vibecode', local, entry)
            absent = self.save('absent.json', [] if host == 'claude' else {'marketplaces': []})
            moved = self.save('moved.json', json.loads(Path(checkout).read_text().replace(folder, folder + '-2')))
            with self.subTest(host=host):
                official = self.save('official.json', official)
                for before in (official, absent, moved):
                    self.refused('ready', host, 'dev', None, before, checkout, says='changed after the preview')
                self.refused('ready', host, 'dev', None, checkout, official, says='changed after the preview')
                self.assertEqual(self.call('ready', host, 'dev', None, checkout), ['ok: the catalog delivers dev'])
                self.assertEqual(self.call('ready', host, 'dev', None, absent, official), ['ok: the catalog delivers dev'])

    def test_installed_comes_before_a_removal(self):
        def listing(name, *found):
            return Path(self.plugins('claude', *found)).rename(self.dir / name).as_posix()
        before = listing('before.json', (DEV, 'user', None, '0.3.7-dev'), (RELEASE, 'project', '/c', '0.3.6'))
        both = [(DEV, 'user', None, '0.3.7-dev'), (RELEASE, 'user', None, '0.3.7'), (RELEASE, 'project', '/c', '0.3.7')]
        self.assertEqual(self.call('installed', 'claude', '0.3.7', before, None, listing('now.json', *both)),
                         [f'ok: {RELEASE} 0.3.7'])
        self.refused('done', 'claude', '0.3.7', before, None, listing('now.json', *both), says='alone')
        self.assertEqual(self.call('done', 'claude', '0.3.7', before, None, listing('now.json', *both[1:])),
                         [f'ok: {RELEASE} 0.3.7'])
        for step in ('installed', 'done'):
            for missing in (both[1:2], both[2:], [*both[1:], (RELEASE, 'local', '/d', '0.3.7')]):
                with self.subTest(step=step, missing=missing):
                    self.refused(step, 'claude', '0.3.7', before, None, listing('now.json', *missing), says='places')
            self.refused(step, 'claude', '0.3.7', before, None,
                         listing('now.json', both[1], (RELEASE, 'project', '/c', '0.3.6')), says='not at 0.3.7')

    def test_unknown_installs_and_the_older_catalog_are_refused(self):
        self.refused('plan', 'codex', '0.3.7', self.plugins('codex', 'finolabs-vibecode@Finolabs'),
                     self.catalogs('codex'), says='migrate first')
        self.refused('plan', 'codex', '0.3.7', self.plugins('codex', DEV),
                     self.catalogs('codex', extra=[{'name': 'Finolabs'}]), says='migrate first')
        for found in (['finolabs-vibecode@other'], [], [(RELEASE, 'managed', None, '1')],
                      [(RELEASE, 'project', None, '1')], [(RELEASE, 'project', 'relative', '1')],
                      [(RELEASE, 'local', '/a\nrun: x', '1')]):
            with self.subTest(found=found):
                self.refused('plan', 'claude', '0.3.7', self.plugins('claude', *found), self.catalogs('claude'))
        self.refused('plan', 'claude', '0.3.7; x', self.plugins('claude', RELEASE), self.catalogs('claude'))
        self.refused('plan', 'claude', '0.3.7', str(self.dir / 'absent'), self.catalogs('claude'))

    def test_done_needs_the_wanted_copy_alone_at_the_target(self):
        good = self.plugins('claude', (RELEASE, 'user', None, '0.3.7'), (RELEASE, 'local', '/c', '0.3.7'))
        self.assertEqual(self.call('done', 'claude', '0.3.7', good), [f'ok: {RELEASE} 0.3.7'])
        for found in ([(RELEASE, 'user', None, '0.3.7-dev')], [(RELEASE, 'user', None, '0.3.6')],
                      [(RELEASE, 'user', None, '0.3.7'), (DEV, 'user', None, '0.3.7')], [(DEV, 'user', None, '0.3.7')], []):
            with self.subTest(found=found):
                self.refused('done', 'claude', '0.3.7', self.plugins('claude', *found))
        self.assertEqual(self.call('done', 'codex', 'dev', self.plugins('codex', (DEV, 'user', None, '0.3.8-dev'))),
                         [f'ok: {DEV}'])


if __name__ == '__main__':
    unittest.main()
