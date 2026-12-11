"""Tests for skills/status/scripts/refresh.py: the six metrics from a fixture store and ledger, and the files it writes."""

import importlib.util
import io
from decimal import Decimal
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tests.data_root_fixture import account
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
REFRESH = ROOT / "skills/status/scripts/refresh.py"
LEDGER = ROOT / "skills/delegate/scripts/ledger.py"
PAGE = ROOT / "skills/status/assets/dashboard.html"
X, Y = "aaaaaaaa", "bbbbbbbb"


class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = account(self, Path(self.tmp.name) / "home")
        self.dir = self.home / ".finolabs/vibecode/state"
        self.ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.ledger.parent.mkdir(parents=True)
        self.env = {"PATH": os.defpath, "HOME": str(self.home), "FNL_STATE_DIR": str(self.dir), "ORCHESTRATION_LEDGER": str(self.ledger)}
        self.env.pop("FNL_METRICS", None)
        self.at = datetime.now(timezone.utc)

    def project_setting(self, repo, key, value):
        """Write a repository's own settings file and its approval, as project_progress.py's setters do."""
        spec = importlib.util.spec_from_file_location('project_store_refresh', ROOT / 'scripts/project_store.py')
        store = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(store)
        store.write_setting(repo, key, value)
        return store

    def refresh(self, *args, check=True, cwd=None):
        result = subprocess.run([sys.executable, "-I", str(REFRESH), *args], capture_output=True, text=True, env=self.env,
                                cwd=cwd)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_progress_local_metadata_consent_refresh_overwrite_and_purge(self):
        repo = Path(self.tmp.name).resolve() / 'private-project'
        repo.mkdir()
        (repo / '.git').mkdir()
        tasks = repo / 'specs/003-private/tasks.md'
        tasks.parent.mkdir(parents=True)
        tasks.write_text('## Phase 1: secret\n- [ ] T012 US1 private <script>\n')
        self.ledger.parent.joinpath('host.md').write_text('## Project progress\n- Project progress: on\n')
        def run():
            result = subprocess.run([sys.executable, '-I', str(REFRESH), 'run'], cwd=repo,
                                    capture_output=True, text=True, env=self.env)
            self.assertEqual(result.returncode, 0, result.stderr)
            return self.data().get('progress')
        self.assertIsNone(run())
        self.consent()
        self.write_events([self.event(0, 's', X, 'task', id='T012')])
        events = {p: p.read_bytes() for p in self.dir.glob('events-*.jsonl')}
        block = run()
        self.assertRegex(block['current'], r'^[0-9a-f]{8}$')
        self.assertLessEqual(len(block['repositories']), 5)
        current = block['repositories'][block['current']]
        self.assertEqual(current['features'][0]['tasks'][0]['id'], 'T012')
        self.assertTrue(block['notice'])
        self.assertNotIn('secret', json.dumps(block))
        self.assertNotIn('<script>', json.dumps(block))
        tasks.write_text('- [x] T012 US1\n')
        block = run()
        self.assertFalse(block['notice'])
        self.assertEqual(block['repositories'][block['current']]['features'][0]['done'], 1)
        self.assertEqual({p: p.read_bytes() for p in events}, events)
        self.env['FNL_PROGRESS'] = 'off'
        self.assertIsNone(run())
        self.env.pop('FNL_PROGRESS')
        self.refresh('purge', '--yes')
        self.assertFalse((self.dir / 'data.js').exists())

    def test_pipeline_data_js_privacy_and_retained_metadata_from_real_shaped_documents(self):
        self.consent()
        self.ledger.parent.joinpath('host.md').write_text('# Host\n')
        repo = Path(self.tmp.name).resolve() / 'synthetic-folder'
        (repo / '.git').mkdir(parents=True)
        self.project_setting(repo, 'ledger', 'synthetic-alias')
        docs = repo / 'docs/specs'
        docs.mkdir(parents=True)
        (docs / 'index.md').write_text('| Spec | Status |\n| --- | --- |\n'
            '| [PRIVATE TITLE](alpha.md) | PRIVATE no status |\n| [PRIVATE TITLE](release.md) | In progress |\n')
        (docs / 'alpha.md').write_text('# PRIVATE TITLE\nStatus: owner decisions settled PRIVATE\n')
        (docs / 'release.md').write_text('# Release PRIVATE TITLE\nStatus: merged; release pull request open.\n'
            '| # | Package | Design | Status |\n| --- | --- | --- | --- |\n'
            '| 1 | PRIVATE TITLE | [PRIVATE](alpha.md) | merged (pull request 97) |\n'
            '| 2 | PRIVATE TITLE | PRIVATE | moved to 0.2.0 |\n')
        self.ledger.write_text('\n'.join(json.dumps(row) for row in [
            dict(event='start', id='one', ts=self.at.isoformat(), project='synthetic-alias', task='PRIVATE LABEL',
                 kind='implement', grade='hard', agent='codex', model='m', reason='routing'),
            dict(event='finish', id='one', ts=self.at.isoformat(), outcome='accepted', rework_rounds=0)]) + '\n')
        self.refresh('run', '--cwd', str(repo))
        data = self.data()
        code = data['progress']['current']
        project = data['progress']['repositories'][code]
        self.assertEqual((project['source'], project['recognition'], project['ledger_join']), ('docs/specs', 'index', 'configured'))
        self.assertEqual(project['work'], {'done': 1})
        self.assertEqual([f['state'] for f in project['features']], ['done', 'deferred'])
        raw = (self.dir / 'data.js').read_text()
        for private in ('PRIVATE', 'alpha.md', 'release.md', 'owner decisions', 'synthetic-alias', str(repo)):
            self.assertNotIn(private, raw)
        self.refresh('run', '--cwd', str(repo.parent))
        carried = self.data()['progress']['repositories'][code]
        self.assertEqual(carried['features'], project['features'])
        for key in ('source', 'recognition', 'ledger_join', 'work'):
            self.assertEqual(carried[key], project[key])
        # A second repository's Spec Kit snapshot also retains its artefact/hint metadata.
        other = repo.parent / 'synthetic-second'
        (other / '.git').mkdir(parents=True)
        feature = other / 'specs/016-synthetic'
        feature.mkdir(parents=True)
        (feature / 'spec.md').write_text('**Status**: Draft\nPRIVATE\n')
        (feature / 'plan.md').write_text('PRIVATE\n')
        (feature / 'research.md').write_text('PRIVATE\n')
        (feature / 'review-code-final.md').write_text('PRIVATE\n')
        self.refresh('run', '--cwd', str(other))
        second_code = self.data()['progress']['current']
        second = self.data()['progress']['repositories'][second_code]
        self.refresh('run', '--cwd', str(repo.parent))
        carried = self.data()['progress']['repositories'][second_code]
        self.assertEqual(carried['features'], second['features'])
        self.assertNotIn('PRIVATE', (self.dir / 'data.js').read_text())

    def test_previous_projects_retains_fixed_progress_failure_reasons(self):
        self.consent()
        self.ledger.parent.joinpath('host.md').write_text('# Host\n')
        for reason in ('progress timed out', 'progress unavailable', 'no repository'):
            data = {'progress': {'repositories': {'aaaaaaaa': {'features': [], 'reason': reason}}}}
            (self.dir / 'data.js').write_text('window.FNL_DATA = ' + json.dumps(data) + ';\n')
            self.refresh('run', '--cwd', str(Path(self.tmp.name).resolve()))
            self.assertEqual(self.data()['progress']['repositories']['aaaaaaaa']['reason'], reason)

    def test_work_record_data_privacy_retention_and_closed_marks(self):
        self.consent()
        repo = Path(self.tmp.name).resolve() / 'repo'
        (repo / '.git').mkdir(parents=True)
        docs = repo / 'docs/specs'
        docs.mkdir(parents=True)
        (docs / 'PRIVATE.md').write_text('# PRIVATE title\nStatus: in progress; PRIVATE\n'
            '## Goal and acceptance\n- [x] AC1 PRIVATE\n## Plan\nPRIVATE\n'
            '## Tasks\n- [x] T1 PRIVATE\n## Evidence\nPRIVATE command\n')
        code = __import__('hashlib').sha256(str(repo).encode()).hexdigest()[:8]
        self.ledger.parent.joinpath('host.md').write_text('# Host\n')
        self.project_setting(repo, 'ledger', 'PRIVATE alias')
        self.project_setting(repo, 'tasks', 'PRIVATE.md')
        self.write_events([self.event(0, 's', X, 'session_start', host='codex')])
        events_before = {path: path.read_bytes() for path in self.dir.glob('events-*.jsonl')}
        self.refresh('run', '--cwd', str(repo))
        original = self.data()
        project = original['progress']['repositories'][code]
        self.assertEqual(project['source'], 'work-record')
        self.assertEqual(project['features'][0]['status_mark'], 'status-not-updated')
        self.assertNotIn('PRIVATE', (self.dir / 'data.js').read_text())
        self.refresh('run', '--cwd', str(repo.parent))
        self.assertEqual(self.data()['progress']['repositories'][code]['features'], project['features'])
        for bad in ('PRIVATE', {'model': 'PRIVATE'}, 123, True):
            tampered = json.loads(json.dumps(original))
            tampered['progress']['repositories'][code]['features'][0]['status_mark'] = bad
            (self.dir / 'data.js').write_text('window.FNL_DATA = ' + json.dumps(tampered) + ';\n')
            self.refresh('run', '--cwd', str(repo.parent))
            self.assertNotIn(code, self.data()['progress']['repositories'])
        for bad in ('PRIVATE', {'skipped': 'PRIVATE'}, {'skipped': True}, {'skipped': -1}):
            tampered = json.loads(json.dumps(original))
            tampered['progress']['repositories'][code]['work_records'] = bad
            (self.dir / 'data.js').write_text('window.FNL_DATA = ' + json.dumps(tampered) + ';\n')
            self.refresh('run', '--cwd', str(repo.parent))
            self.assertNotIn(code, self.data()['progress']['repositories'])
        self.assertEqual(events_before, {path: path.read_bytes() for path in self.dir.glob('events-*.jsonl')})
        host = self.ledger.parent / 'host.md'
        host_before = host.read_bytes()
        self.refresh('purge', '--yes')
        self.assertEqual(host.read_bytes(), host_before)

    def test_progress_builders_never_open_repository_instruction_files(self):
        self.consent()
        self.ledger.parent.joinpath('host.md').write_text('# Host\n')
        repo = Path(self.tmp.name).resolve() / 'repo'
        (repo / '.git').mkdir(parents=True)
        (repo / 'docs/specs').mkdir(parents=True)
        (repo / 'docs/specs/work.md').write_text('Status: draft\n## Plan\nx\n## Tasks\n- [ ] T1\n')
        for folder in (repo, repo / 'docs/specs'):
            for name in ('CLAUDE.md', 'AGENTS.md'):
                (folder / name).write_text('PRIVATE instructions\n')
        spec = importlib.util.spec_from_file_location('refresh_guard', REFRESH)
        refresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(refresh)
        original = os.open
        def guarded(path, *args, **kwargs):
            if isinstance(path, (str, bytes, os.PathLike)):
                self.assertNotIn(os.fsdecode(path).split('/')[-1], ('CLAUDE.md', 'AGENTS.md'))
            return original(path, *args, **kwargs)
        with mock.patch('os.open', side_effect=guarded):
            for path in (ROOT / 'scripts/project_progress.py', ROOT / 'skills/status/scripts/project_progress.py',
                         ROOT / 'skills/setup/scripts/project_progress.py'):
                spec = importlib.util.spec_from_file_location('progress_guard', path)
                pp = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(pp)
                self.assertEqual(pp.collect(repo, 'aaaaaaaa')['source'], 'work-record')
            self.assertIsNotNone(refresh.progress_metrics([], {'processes': [], 'snapshot': {'reason': 'off'}}, repo))
            self.assertIsNotNone(refresh.build(cwd=repo))
            for instruction in ('CLAUDE.md', 'AGENTS.md'):
                self.ledger.parent.joinpath('host.md').write_text('## Project progress\n- Task file: ' + instruction + '\n')
                with mock.patch.object(refresh.pp, 'work_records', return_value=[]), mock.patch.object(refresh.pp, 'repository_documents', return_value=('none', 'none', [])):
                    self.assertIsNotNone(refresh.progress_metrics([], {'processes': [], 'snapshot': {'reason': 'off'}}, repo))

    def test_pipeline_snapshot_rejects_text_in_new_enum_fields(self):
        self.consent()
        self.ledger.parent.joinpath('host.md').write_text('# Host\n')
        repo = Path(self.tmp.name).resolve() / 'synthetic'
        (repo / '.git').mkdir(parents=True)
        spec = repo / 'specs/001-synthetic/spec.md'
        spec.parent.mkdir(parents=True)
        spec.write_text('**Status**: Draft\n')
        self.refresh('run', '--cwd', str(repo))
        original = self.data()
        code = original['progress']['current']
        for field, bad in [('source', 'PRIVATE TITLE'), ('recognition', 'PRIVATE TITLE'), ('ledger_join', 'PRIVATE TITLE'),
                           ('source', {'model': 'PRIVATE-TITLE'}), ('ledger_join', 123)]:
            tampered = json.loads(json.dumps(original))
            tampered['progress']['repositories'][code][field] = bad
            (self.dir / 'data.js').write_text('window.FNL_DATA = ' + json.dumps(tampered) + ';\n')
            self.refresh('run', '--cwd', str(repo.parent))
            self.assertNotIn(code, self.data()['progress']['repositories'])
            self.assertNotIn('PRIVATE', (self.dir / 'data.js').read_text())
        tampered = json.loads(json.dumps(original))
        tampered['progress']['repositories'][code]['features'][0]['status_hint'] = 'PRIVATE TITLE'
        (self.dir / 'data.js').write_text('window.FNL_DATA = ' + json.dumps(tampered) + ';\n')
        self.refresh('run', '--cwd', str(repo.parent))
        self.assertNotIn('PRIVATE', (self.dir / 'data.js').read_text())

    def test_multiple_project_snapshots_and_quota_metadata(self):
        self.consent()
        self.ledger.parent.joinpath('host.md').write_text('# Host\n')
        quota = self.dir / 'quota'
        quota.mkdir(mode=0o700, exist_ok=True)
        (quota / 'quota.json').write_text(json.dumps({'codex': {'default': {
            'measured': self.at.isoformat(), 'source': 'local', 'groups': [
                {'name': 'five-hour', 'window': '5h', 'remaining_fraction': .08, 'reset_time': None}]}}}))
        codes = []
        for n in range(6):
            repo = Path(self.tmp.name).resolve() / ('project%d' % n)
            (repo / '.git').mkdir(parents=True)
            tasks = repo / 'specs/001-test/tasks.md'
            tasks.parent.mkdir(parents=True)
            tasks.write_text('- [ ] T1 US1\n')
            result = subprocess.run([sys.executable, '-I', str(REFRESH), 'run', '--cwd', str(repo)],
                                    env=self.env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            block = self.data()['progress']
            codes.append(block['current'])
            self.assertEqual(len(block['repositories']), min(n + 1, 5))
        self.assertNotIn(codes[0], block['repositories'])
        self.assertEqual(self.data()['running']['quota'][1]['pools'][0]['remaining_fraction'], .08)
        self.assertIn('updated', block['repositories'][codes[-1]])
        # A refresh outside a repository must not erase the other last-written projects.
        result = subprocess.run([sys.executable, '-I', str(REFRESH), 'run', '--cwd', str(Path(self.tmp.name).resolve())],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(self.data()['progress']['repositories']), set(codes[-5:]))

    def test_active_strip_rebuilt_with_labels_retained_cards_and_purge(self):
        # HOME alone does not redirect the account anchor; setUp also injects the
        # synthetic passwd home and guards real-account reads in every child.
        self.env['HOME'] = str(self.home)
        self.consent()
        repo = Path(self.tmp.name).resolve() / 'active-project'
        (repo / '.git').mkdir(parents=True)
        tasks = repo / 'specs/001-test/tasks.md'
        tasks.parent.mkdir(parents=True)
        tasks.write_text('- [x] T1 US1\n- [ ] T2 US1\n- [ ] T3 US1\n')
        self.ledger.parent.joinpath('host.md').write_text('# Host\n')
        self.refresh('run', '--cwd', str(repo))
        code = self.data()['progress']['current']
        self.project_setting(repo, 'label', 'My project')
        self.write_events([self.event(12, 'session1', code, 'session_start', host='codex', dispatch=None, source='startup'),
                           self.event(11, 'session1', code, 'skill', name='status'),
                           self.event(30, 'session2', X, 'session_start', host='claude', dispatch=None, source='startup')])
        self.refresh('run', '--cwd', str(repo))
        progress = self.data()['progress']
        active = progress['active']
        self.assertEqual([r['repo'] for r in active], [code])
        self.assertEqual(active[0]['label'], 'My project')
        self.assertEqual(active[0]['hosts'], ['codex'])
        self.assertEqual(active[0]['percent'], 33)
        self.assertEqual(set(active[0]), {'repo', 'label', 'hosts', 'sessions', 'last', 'percent'})
        # Old activity, even arbitrary text/unknown keys, is never carried over.
        tampered = self.data()
        tampered['progress']['active'] = [{'repo': 'ffffffff', 'label': '<script>private', 'path': 'private'}]
        (self.dir / 'data.js').write_text('window.FNL_DATA = ' + json.dumps(tampered) + ';\n')
        # Outside the repository its own label is unreachable and it was never registered: not shown.
        self.refresh('run', '--cwd', str(Path(self.tmp.name).resolve()))
        self.assertEqual(self.data()['progress']['active'], [])
        tampered = self.data()
        tampered['progress']['active'] = [{'repo': 'ffffffff', 'label': '<script>private', 'path': 'private'}]
        (self.dir / 'data.js').write_text('window.FNL_DATA = ' + json.dumps(tampered) + ';\n')
        self.refresh('run', '--cwd', str(repo))
        rebuilt = self.data()['progress']
        self.assertEqual(rebuilt['active'], active)
        self.assertIn(code, rebuilt['repositories'])
        self.assertNotIn('private', json.dumps(rebuilt))
        self.write_events([])
        for path in self.dir.glob('events-*.jsonl'):
            path.unlink()
        self.refresh('run', '--cwd', str(repo))
        self.assertEqual(self.data()['progress']['active'], [])
        self.refresh('purge', '--yes')
        self.assertFalse((self.dir / 'data.js').exists())
        self.assertFalse(list(self.dir.glob('events-*.jsonl')))

    def status_here(self, repo, *extra):
        result = subprocess.run([sys.executable, '-I', str(REFRESH), 'run', '--register-here', *extra],
                                cwd=repo, capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_registration_requires_consent_is_private_sanitised_and_label_wins(self):
        repo = Path(self.tmp.name).resolve() / ('  Démo<>_' + 'x' * 45)
        (repo / '.git').mkdir(parents=True)
        nested = repo / 'nested'
        nested.mkdir()
        projects = self.dir / 'projects.json'
        self.status_here(nested)
        self.assertFalse(projects.exists())
        self.consent()
        self.ledger.parent.joinpath('host.md').write_text('# Host\n')
        self.status_here(nested)
        names = json.loads(projects.read_text())
        code, name = next(iter(names.items()))
        self.assertRegex(code, r'^[0-9a-f]{8}$')
        self.assertEqual(name, ('D-mo--_' + 'x' * 45)[:40])
        self.assertEqual(projects.stat().st_mode & 0o777, 0o600)
        self.assertEqual(projects.parent.stat().st_mode & 0o777, 0o700)
        self.write_events([self.event(1, 's', code, 'session_start', host='codex', dispatch=None, source='startup')])
        self.status_here(nested)
        self.assertEqual(self.data()['progress']['active'][0]['label'], name)
        self.ledger.parent.joinpath('host.md').write_text('## Project labels\n- ' + code + ': Host label\n')
        self.status_here(nested)
        self.assertEqual(self.data()['progress']['active'][0]['label'], name)
        self.project_setting(repo, 'label', 'Owner label')
        self.status_here(nested)
        self.assertEqual(self.data()['progress']['active'][0]['label'], 'Owner label')
        self.assertEqual(self.data()['progress']['repositories'][code]['label'], 'Owner label')
        self.refresh('purge', '--yes')
        self.assertFalse(projects.exists())
        self.assertIn('Host label', self.ledger.parent.joinpath('host.md').read_text())

    def test_hook_refresh_never_registers_even_with_flag_and_non_repo_is_skipped(self):
        self.consent()
        repo = Path(self.tmp.name).resolve() / 'hook-project'
        (repo / '.git').mkdir(parents=True)
        self.refresh('run', '--cwd', str(repo))
        self.refresh('run', '--cwd', str(repo), '--register-here')
        self.assertFalse((self.dir / 'projects.json').exists())
        self.status_here(Path(self.tmp.name))
        self.assertFalse((self.dir / 'projects.json').exists())
        # Without the flag, even a refresh inside a repository is not registration.
        result = subprocess.run([sys.executable, '-I', str(REFRESH), 'run'], cwd=repo,
                                capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.dir / 'projects.json').exists())

    def test_registered_names_stay_canonical_and_purge_with_state_override(self):
        self.consent()
        self.env['FNL_STATE_DIR'] = str(Path(self.tmp.name).resolve() / 'alternate-state')
        repo = Path(self.tmp.name).resolve() / 'canonical-project'
        (repo / '.git').mkdir(parents=True)
        self.status_here(repo)
        self.assertTrue((self.dir / 'projects.json').exists())
        self.assertFalse((Path(self.env['FNL_STATE_DIR']) / 'projects.json').exists())
        self.refresh('purge', '--yes')
        self.assertFalse((self.dir / 'projects.json').exists())

    def test_registration_caps_new_entries_and_updates_existing_at_cap(self):
        self.consent()
        repo = Path(self.tmp.name).resolve() / 'named-project'
        (repo / '.git').mkdir(parents=True)
        self.status_here(repo)
        path = self.dir / 'projects.json'
        code = next(iter(json.loads(path.read_text())))
        names = {'%08x' % n: 'Existing' for n in range(49)}
        names[code] = 'Old name'
        path.write_text(json.dumps(names))
        self.status_here(repo)
        self.assertEqual(len(json.loads(path.read_text())), 50)
        self.assertEqual(json.loads(path.read_text())[code], repo.name)
        other = repo.parent / 'new-project'
        (other / '.git').mkdir(parents=True)
        self.status_here(other)
        self.assertEqual(json.loads(path.read_text()), {**names, code: repo.name})

    def test_reviews_use_canonical_labels_even_when_progress_is_off(self):
        self.consent()
        repo = Path(self.tmp.name).resolve() / 'tools'
        (repo / '.git').mkdir(parents=True)
        code = self.project_setting(repo, 'label', 'My tools').repository_code(repo)
        self.ledger.parent.joinpath('host.md').write_text('## Project progress\n- Project progress: off\n\n'
                                                       '## Project labels\n- %s: Host tools\n' % code)
        self.write_events([self.event(0, 's', code, 'review', pr=31, verdict='APPROVE', kind='code')])
        self.refresh('run', cwd=repo)
        data = self.data()
        self.assertIsNone(data['progress'])
        self.assertEqual(data['reviews'][0].get('label'), 'My tools')
        # Outside the repository its label is not reachable, and the host.md section is never read.
        self.refresh('run', cwd=repo.parent)
        self.assertEqual(self.data()['reviews'][0].get('label'), 'repo ' + code[:4])

    # Acceptance 1: ledger writes bypass only the age throttle.
    def test_freshness_newer_ledger_bypasses_throttle_older_or_absent_does_not(self):
        self.consent()
        self.refresh("run")
        data = self.dir / "data.js"
        original = data.read_bytes()
        built = data.stat().st_mtime
        self.refresh("run", "--throttle", "10")
        self.assertEqual(data.stat().st_mtime, built)
        self.fixture_ledger()
        os.utime(self.ledger, (built - 1, built - 1))
        self.refresh("run", "--throttle", "10")
        self.assertEqual(data.stat().st_mtime, built)
        os.utime(self.ledger, (built + 1, built + 1))
        self.refresh("run", "--throttle", "10")
        self.assertNotEqual(data.read_bytes(), original)
        self.assertEqual(sum(row["runs"] for row in self.data()["delegation"]), 2)

    # Acceptance 3: freshness reports source times, with null for missing sources.
    def test_freshness_build_host_ledger_and_quota_ages(self):
        self.consent()
        self.write_events([
            self.event(30, "a", X, "session_start", host="claude", dispatch=None, source="startup"),
            self.event(2, "a", X, "first_edit"),
            self.event(20, "b", X, "session_start", host="codex", dispatch=None, source="startup"),
            self.event(1, "c", X, "session_start", host="antigravity", dispatch=None, source="startup")])
        self.ledger.write_text(json.dumps({"ts": (self.at - timedelta(minutes=3)).isoformat()}) + "\n")
        quota = self.dir / "quota"
        quota.mkdir(mode=0o700)
        (quota / "quota.json").write_text(json.dumps({"codex": {"default": {
            "measured": (self.at - timedelta(hours=4)).isoformat(), "source": "app-server", "groups": []}}}))
        self.refresh("run")
        d = self.data()
        fresh = d["freshness"]
        self.assertEqual(fresh["built_at"], d["generated"])
        self.assertEqual(fresh["latest_event"], {"claude": self.event(2, "a", X, "first_edit")["ts"],
                         "codex": self.event(20, "b", X, "session_start")["ts"],
                         "antigravity": self.event(1, "c", X, "session_start")["ts"]})
        self.assertAlmostEqual(fresh["ledger_age_seconds"], 180, delta=3)
        self.assertAlmostEqual(fresh["quota_age_seconds"], 14400, delta=3)

    def test_freshness_missing_or_malformed_sources_are_not_zero_age(self):
        self.refresh("run")
        fresh = self.data()["freshness"]
        self.assertEqual(fresh["latest_event"], {})
        self.assertIsNone(fresh["ledger_age_seconds"])
        self.assertIsNone(fresh["quota_age_seconds"])
        self.ledger.write_text('{"ts":"invalid"}\n')
        quota = self.dir / "quota"
        quota.mkdir(mode=0o700)
        (quota / "quota.json").write_text('{"bad":null}')
        self.refresh("run")
        self.assertIsNone(self.data()["freshness"]["ledger_age_seconds"])
        self.assertIsNone(self.data()["freshness"]["quota_age_seconds"])

    # Acceptance 2: real elapsed time, no parent timeout or shorter test cap.
    def test_detached_run_exits_itself_at_twenty_seconds_and_releases_lock(self):
        wrapper = Path(self.tmp.name) / "capped.py"
        wrapper.write_text(
            "import importlib.util, sys, time\n"
            f"spec = importlib.util.spec_from_file_location('refresh_cap', {str(REFRESH)!r})\n"
            "refresh = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(refresh)\n"
            "refresh.build = lambda: time.sleep(30)\n"
            "sys.argv = ['refresh.py', 'run']\nrefresh.main()\n")
        before = time.monotonic()
        done = subprocess.run([sys.executable, "-I", str(wrapper)], env=self.env, capture_output=True, timeout=25)
        elapsed = time.monotonic() - before
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreaterEqual(elapsed, 19)
        self.assertLess(elapsed, 24)
        self.assertFalse((self.dir / "data.js").exists())
        import fcntl
        with (self.dir / "refresh.lock").open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_low_revoke_requires_explicit_yes_flag(self):
        self.consent()
        before = (self.dir / "consent.json").read_bytes()
        result = self.refresh("consent", "--revoke", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "consent: pass --yes once the user has confirmed\n")
        self.assertEqual((self.dir / "consent.json").read_bytes(), before)
        self.refresh("consent", "--revoke", "--yes")
        self.assertFalse((self.dir / "consent.json").exists())

    # Running-agents acceptance 3: synthetic snapshot, real canonical consent/ledger.
    def running_module(self):
        spec = importlib.util.spec_from_file_location("refresh_running", REFRESH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_parallel_capacity_is_per_project_with_default_source_and_ignored_legacy_limits(self):
        self.consent()
        repo = Path(self.tmp.name).resolve() / 'demo'
        (repo / '.git').mkdir(parents=True)
        module = self.running_module()
        code = module.ps.repository_code(repo)
        host = self.ledger.parent / 'host.md'
        host.write_text('## Limits\n- Parallel dispatches: at most 12 at one time.\n'
                        '## Project settings\n- %s parallel: 9\n' % code)
        self.project_setting(repo, 'parallel', '6')
        self.project_setting(repo, 'parallel-caps', 'codex=3, claude=4')
        rows = [dict(event='start', id=str(n), ts=self.at.isoformat(), project=name, task='t',
                     kind='implement', grade='hard', model='m', reason='routing', agent=agent)
                for n, (name, agent) in enumerate((('demo', 'claude-session'), ('demo', 'subagent'),
                                                   ('demo', 'codex'), ('demo', 'codex'), ('demo', 'codex'),
                                                   ('elsewhere', 'codex')))]
        self.ledger.write_text('\n'.join(map(json.dumps, rows)))
        original = self.ledger.read_bytes()
        self.refresh('run', cwd=repo)
        block = self.data()['running']
        self.assertEqual(block['parallel_limit'], 6)
        self.assertEqual((block['parallel_source'], block['parallel_project']), ('project settings', None))
        self.assertEqual(block['family_slots'], dict(claude=dict(open=2, cap=4), codex=dict(open=3, cap=3),
                                                   antigravity=dict(open=0, cap=None), zcode=dict(open=0, cap=None)))
        self.assertEqual(original, self.ledger.read_bytes())
        # An approved file that was edited or deleted is unknown and says settings need setup, never the default.
        settings = repo / '.finolabs/vibecode/settings.json'
        settings.write_text(json.dumps({'version': 1, 'parallel': '32'}))
        self.refresh('run', cwd=repo)
        block = self.data()['running']
        self.assertEqual((block['parallel_limit'], block['family_slots'], block['parallel_source']),
                         (None, None, 'settings need setup'))
        settings.unlink()
        self.refresh('run', cwd=repo)
        self.assertEqual(self.data()['running']['parallel_source'], 'settings need setup')
        # With no approval record either, the repository was never configured: the default.
        (self.ledger.parent / 'state/settings-approved' / (code + '.json')).unlink()
        self.refresh('run', cwd=repo)
        block = self.data()['running']
        self.assertEqual((block['parallel_limit'], block['parallel_source']), (3, 'default'))
        host.write_text('## Limits\n- Parallel dispatches: at most 12 at one time.\n')
        self.refresh('run', cwd=repo)
        block = self.data()['running']
        self.assertEqual((block['parallel_limit'], block['parallel_source']), (3, 'default'))
        host.chmod(0o666)
        self.refresh('run', cwd=repo)
        block = self.data()['running']
        self.assertEqual((block['parallel_limit'], block['family_slots'], block['parallel_source']),
                         (None, None, 'unknown'))

    def test_hook_cwd_selects_the_repository_and_only_a_permitted_name_reaches_the_page_data(self):
        self.consent()
        repo = Path(self.tmp.name).resolve() / 'demo'
        (repo / '.git').mkdir(parents=True)
        neutral = Path(self.tmp.name).resolve() / 'neutral'
        neutral.mkdir()
        module = self.running_module()
        code = module.ps.repository_code(repo)
        host = self.ledger.parent / 'host.md'
        host.write_text('# Host\n')
        self.project_setting(repo, 'parallel', '3')
        self.project_setting(repo, 'ledger', 'PrivateAlias')
        self.ledger.write_text(json.dumps(dict(event='start', id='1', ts=self.at.isoformat(), project='PrivateAlias',
                                               task='t', kind='implement', grade='hard', model='m',
                                               reason='routing', agent='codex')))
        self.refresh('run', '--cwd', str(repo), cwd=neutral)
        block = self.data()['running']
        self.assertEqual((block['parallel_limit'], block['family_slots']['codex']['open']), (3, 1))
        self.assertIsNone(block['parallel_project'])
        self.assertNotIn('PrivateAlias', json.dumps(block['family_slots']) + str(block['parallel_project']))
        self.project_setting(repo, 'label', 'Demo label')
        self.refresh('run', '--cwd', str(repo), cwd=neutral)
        self.assertEqual(self.data()['running']['parallel_project'], 'Demo label')
        self.refresh('run', '--cwd', str(neutral), cwd=neutral)
        block = self.data()['running']
        self.assertEqual((block['parallel_limit'], block['parallel_source'], block['parallel_project']),
                         (3, 'default', None))

    def test_slot_metrics_validates_numeric_schema_and_projects_only_known_fields(self):
        module = self.running_module()
        state = dict(limit=8, source='project settings', scope=dict(code='aaaaaaaa', project='demo'), families={
            family: dict(open=2, cap=None, private='PRIVATE') for family in module.ps.FAMILIES})
        with mock.patch.object(module.ps, 'status', return_value=state):
            result = module.slot_metrics()
        self.assertNotIn('PRIVATE', json.dumps(result))
        self.assertEqual(set(result), {'parallel_limit', 'family_slots', 'parallel_source', 'parallel_project'})
        with mock.patch.object(module.ps, 'status', side_effect=RecursionError):
            self.assertIsNone(module.slot_metrics()['parallel_limit'])
        for field, value in [('limit', True), ('limit', 33), ('limit', '8'), ('source', 'PRIVATE')]:
            bad = dict(state, **{field: value})
            with mock.patch.object(module.ps, 'status', return_value=bad):
                self.assertEqual(module.slot_metrics()['parallel_source'], 'unknown')
        for field, value in [('open', True), ('open', -1), ('open', '2'), ('cap', True), ('cap', 0), ('cap', 9)]:
            bad = dict(state, families={**state['families'], 'codex': dict(open=2, cap=None)})
            bad['families']['codex'][field] = value
            with mock.patch.object(module.ps, 'status', return_value=bad):
                self.assertIsNone(module.slot_metrics()['parallel_limit'])

    def test_live_sessions_distinct_window_boundary_future_and_cap(self):
        module = self.running_module()
        at = self.at
        def event(sid, minutes, kind='skill', host=None):
            row = dict(sid=sid, ts=(at - timedelta(minutes=minutes)).isoformat(), event=kind)
            if host is not None:
                row['host'] = host
            return row
        rows = [event('coordinator', 60, 'session_start', 'claude'),
                event('coordinator', 1), event('coordinator', 2),
                event('child', 10, 'session_start', 'claude'),
                event('idle', 15, 'session_start', 'claude'),
                event('future', -1, 'session_start', 'antigravity'),
                event('unknown', 0), event('agy', 0, 'session_start', 'antigravity')]
        for n in range(105):
            rows.append(event('codex%d' % n, 14.999, 'session_start', 'codex'))
        self.assertEqual(module.live_sessions(rows, at.isoformat()),
                         dict(window_minutes=15, claude=2, codex=99, antigravity=1))
        self.assertEqual(module.live_sessions([], at.isoformat()),
                         dict(window_minutes=15, claude=0, codex=0, antigravity=0))

    def test_live_sessions_are_built_from_existing_events_with_snapshot_off(self):
        self.consent()
        rows = [self.event(85 * 24 * 60, 'parent', X, 'session_start', host='claude', dispatch=None, source='startup'),
                self.event(1, 'parent', X, 'skill', name='status'),
                self.event(2, 'child', X, 'session_start', host='codex', dispatch=None, source='startup')]
        self.write_events(rows)
        before = {p: p.read_bytes() for p in self.dir.glob('events-*.jsonl')}
        self.refresh('run')
        running = self.data()['running']
        self.assertEqual(running['live'], dict(window_minutes=15, claude=1, codex=1, antigravity=0))
        self.assertEqual(running['snapshot']['reason'], 'snapshot off')
        self.assertEqual(running['open'], [])
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_quota_all_pools_caps_placeholders_staleness_and_closed_metadata(self):
        module = self.running_module()
        at = self.at
        def entry(names, hours=0):
            return dict(measured=(at - timedelta(hours=hours)).isoformat(), source='PRIVATE SOURCE',
                        prompt='PRIVATE PROMPT', groups=[dict(name=name, window='weekly',
                            remaining_fraction=.5, reset_time=(at + timedelta(days=1)).isoformat(),
                            private='PRIVATE GROUP') for name in names])
        cache = dict(claude={str(n): entry(['week-all', 'session'], hours=n * 4) for n in range(5)},
                     codex=dict(default=entry(['codex'] * 12)))
        folder = self.dir / 'quota'
        folder.mkdir(parents=True, mode=0o700)
        path = folder / 'quota.json'
        path.write_text(json.dumps(cache))
        with mock.patch.dict(os.environ, self.env), mock.patch.object(module.fm, 'now', return_value=at):
            rows = module.quota_meters()
            self.assertEqual([r['agent'] for r in rows], ['claude', 'codex', 'agy'])
            self.assertEqual([len(r['pools']) for r in rows], [8, 8, 0])
            self.assertEqual([q['name'] for q in rows[0]['pools']], ['week-all', 'session'] * 4)
            self.assertEqual([q['unverified'] for q in rows[0]['pools']], [False] * 8)
            self.assertEqual(rows[1]['pools'][0]['name'], 'codex / weekly')
            for row in rows:
                self.assertEqual(set(row), {'agent', 'pools'})
                for pool in row['pools']:
                    self.assertEqual(set(pool), {'name', 'remaining_fraction', 'resets', 'measured', 'unverified',
                                                 'floor', 'below_floor'})
                    self.assertEqual((pool['floor'], pool['below_floor']), (None, False))
            self.assertNotIn('PRIVATE', json.dumps(rows))
            self.assertEqual(rows[0]['pools'][0]['resets'], (at + timedelta(days=1)).isoformat())
            cache['claude'] = {str(n): entry(['week-all']) for n in range(5)}
            cache['codex'] = dict(default=entry(['codex'], hours=-1))
            cache['agy'] = dict(default=dict(measured='PRIVATE TIME', groups=[]))
            path.write_text(json.dumps(cache))
            rows = module.quota_meters()
            self.assertEqual(len(rows[0]['pools']), 4)  # fifth entry is never read
            self.assertTrue(rows[1]['pools'][0]['unverified'])
            self.assertEqual(rows[2]['pools'], [])
            path.write_text('{bad')
            self.assertEqual([r['pools'] for r in module.quota_meters()], [[], [], []])
            path.unlink()
            self.assertEqual([r['pools'] for r in module.quota_meters()], [[], [], []])

    def test_quota_install_expires_at_earliest_reset(self):
        module = self.running_module()
        at = self.at
        folder = self.dir / 'quota'
        folder.mkdir(parents=True, mode=0o700)
        path = folder / 'quota.json'
        for hours, reset_hours, stale in ((2, -1, True), (6, 1, False), (-1, 1, True)):
            entry = dict(measured=(at - timedelta(hours=hours)).isoformat(), groups=[
                dict(name='session', window='5h', remaining_fraction=.02, reset_time=(at + timedelta(hours=reset_hours)).isoformat()),
                dict(name='week-all', window='weekly', remaining_fraction=.02, reset_time=(at + timedelta(days=1)).isoformat())])
            path.write_text(json.dumps(dict(claude=dict(default=entry))))
            with mock.patch.dict(os.environ, self.env), mock.patch.object(module.fm, 'now', return_value=at):
                pools = module.quota_meters()[0]['pools']
            self.assertEqual([p['unverified'] for p in pools], [stale, stale])

    def test_quota_marks_a_weekly_pool_under_its_recorded_floor_like_review_route(self):
        module = self.running_module()
        at = self.at
        def entry(groups, hours=0):
            return dict(measured=(at - timedelta(hours=hours)).isoformat(), groups=[
                dict(name=name, window=window, remaining_fraction=fraction,
                     reset_time=(at + timedelta(days=days)).isoformat()) for name, window, fraction, days in groups])
        cache = dict(
            claude=dict(work=entry([('week-all', 'weekly', .30, 1), ('week-opus', 'weekly', .05, 1),
                                    ('session', '5h', .05, 1)]),
                        home=entry([('week-all', 'weekly', .30, 1)]),
                        old=entry([('week-all', 'weekly', .30, -1)], hours=2)),
            codex=dict(default=entry([('codex', 'weekly', .395, 1), ('codex', '5h', .2, 1)])),
            agy=dict(default=entry([('gemini', 'weekly', .1, -1)])))
        folder = self.dir / 'quota'
        folder.mkdir(parents=True, mode=0o700)
        (folder / 'quota.json').write_text(json.dumps(cache))
        floors = {'claude/work': 40, 'claude/old': 40, 'codex/default': 40, 'agy/default': 40}
        with mock.patch.dict(os.environ, self.env), mock.patch.object(module.fm, 'now', return_value=at), \
                mock.patch.object(module, 'weekly_floors', return_value=floors):
            rows = {r['agent']: r['pools'] for r in module.quota_meters()}
        marks = {agent: [(q['name'], q['floor'], q['below_floor']) for q in pools] for agent, pools in rows.items()}
        self.assertEqual(marks['claude'], [
            ('week-all', 40, True),       # under the floor of this install
            ('week-opus', None, False),   # a model-specific weekly pool has no floor
            ('session', None, False),     # not a weekly pool
            ('week-all', None, False),    # no floor recorded for this install
            ('week-all', 40, False)])     # stale reading: counts for nothing
        # 39.5% is under a 40% floor: the reading's own value decides, as quota_probe.quota_state compares it (round-3
        # review of PR 418).
        self.assertEqual(marks['codex'], [('codex / weekly', 40, True), ('codex / 5h', None, False)])
        self.assertEqual(marks['agy'], [('gemini / weekly', 40, False)])  # its reset has passed

    def test_quota_floor_mark_matches_routing_for_values_at_the_floor(self):
        # PR 418 follow-up: the dashboard rounded to eight places, so 0.199999999 showed at a 20% floor while
        # routing counted reserve. Round-1 code review of PR 440: sweep every floor `setup` accepts (10 to 95), with
        # what the current writer stores at, just above and just below the floor's used percent; the expected mark
        # comes from that original fraction, and routing (quota_probe.install_state) agrees.
        module = self.running_module()
        spec = importlib.util.spec_from_file_location('floor_quota_probe', module.QUOTA_PROBE)
        qp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(qp)
        at = self.at
        reset = (at + timedelta(days=1)).isoformat()
        folder = self.dir / 'quota'
        folder.mkdir(parents=True, mode=0o700)
        for floor in range(10, 96):
            used = 100 - floor
            for spent in (used, used + 1e-9, math.nextafter(used, 101), used - 1e-9, math.nextafter(used, -1)):
                value = qp.remaining(spent)
                with self.subTest(floor=floor, used=spent):
                    entry = dict(measured=at.isoformat(), groups=[
                        dict(name='codex', window='weekly', remaining_fraction=value, reset_time=reset)])
                    (folder / 'quota.json').write_text(json.dumps(dict(codex=dict(default=entry))))
                    with mock.patch.dict(os.environ, self.env), mock.patch.object(module.fm, 'now', return_value=at), \
                            mock.patch.object(module, 'weekly_floors', return_value={'codex/default': floor}):
                        pool = module.quota_meters()[1]['pools'][0]
                    expected = Decimal(repr(value)) * 100 < floor
                    self.assertEqual(pool['below_floor'], expected, value)
                    line = f"codex weekly: {qp.percent_text(value)} remaining, resets {reset}; weekly floor {floor}%"
                    routing = qp.install_state(line, at.isoformat(), 'codex', current=at)
                    self.assertEqual(routing in ('reserve', 'out'), expected, (value, routing))

    def test_weekly_floors_are_empty_without_the_delegate_parser(self):
        module = self.running_module()
        with mock.patch.object(module, 'QUOTA_PROBE', self.dir / 'missing.py'):
            self.assertEqual(module.weekly_floors(), {})

    def snapshot_on(self):
        (self.ledger.parent / "host.md").write_text("## Agent snapshot\n\n- Snapshot: on\n")

    def test_running_merges_open_dispatches_and_family_mismatches_without_events(self):
        self.consent()
        self.snapshot_on()
        start = dict(event="start", id="open", ts=(self.at - timedelta(minutes=12)).isoformat(),
                     project="demo</script>&", task="task", kind="implement", grade="easy",
                     agent="claude", model="m", reason="routing", budget_min=20)
        closed = dict(start, id="closed", agent="codex")
        self.ledger.write_text("\n".join(map(json.dumps, [start, closed,
            dict(event="finish", id="closed", ts=self.at.isoformat(), outcome="accepted", rework_rounds=0)])) + "\n")
        self.write_events([self.event(1, "a", X, "first_edit")])
        before = {p: p.read_bytes() for p in self.dir.glob('events-*')}
        module = self.running_module()
        snap = dict(time=self.at.isoformat(), reason="", apps={"Claude": 2}, processes=[
            dict(family="codex", elapsed_seconds=5, descendants={"other": 1})])
        with mock.patch.dict(os.environ, self.env), mock.patch.object(module.ap, "snapshot", return_value=snap) as probe:
            module.cmd_run(mock.Mock(open=False, throttle=None))
            result = self.data()['running']
            self.assertEqual(len(result['open']), 1)
            row = result['open'][0]
            self.assertEqual(row['budget_min'], 20)
            self.assertAlmostEqual(row['age_min'], 12, delta=.1)
            self.assertTrue(row['check_due'])
            self.assertEqual(row['liveness'], 'unverified')
            self.assertTrue(row['no_process_found'])
            self.assertTrue(result['processes'][0]['not_started_by_coordinator'])
            self.assertEqual(result['snapshot']['time'], snap['time'])
            module.cmd_run(mock.Mock(open=False, throttle=10))
            probe.assert_called_once()
            # A foreground rebuild and a newer ledger still cannot resample in 10s.
            module.cmd_run(mock.Mock(open=False, throttle=None))
            probe.assert_called_once()
            with mock.patch.object(module.ap, 'enabled', return_value=False):
                module.cmd_run(mock.Mock(open=False, throttle=None))
            self.assertEqual(self.data()['running']['processes'], [])
        self.assertEqual(before, {p: p.read_bytes() for p in self.dir.glob('events-*')})
        raw = (self.dir / 'data.js').read_text()
        self.assertNotIn('</script>', raw)
        self.assertNotIn('&', raw)
        self.refresh('purge', '--yes')
        self.assertFalse((self.dir / 'data.js').exists())

    def test_running_snapshot_off_default_invalid_root_and_canonical_consent_only(self):
        module = self.running_module()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(module.ap, 'snapshot') as probe:
            module.build()
            self.snapshot_on()
            module.build()  # snapshot on without metrics consent
            self.consent()
            with mock.patch.dict(os.environ, {'FNL_AGENT_SNAPSHOT': 'off'}):
                module.build()
            with mock.patch.dict(os.environ, {'FNL_METRICS': 'off'}):
                module.build()
            (self.ledger.parent / 'root.json').write_text('{}')
            module.build()
            probe.assert_not_called()

    def consent(self, days="90"):
        self.refresh("consent", "--retention", days)

    def event(self, minutes_ago, sid, repo, event, **fields):
        ts = (self.at - timedelta(minutes=minutes_ago)).isoformat(timespec="milliseconds")
        return {"ts": ts, "sid": sid, "repo": repo, "event": event, **fields}

    def write_events(self, events):
        self.dir.mkdir(parents=True, exist_ok=True)
        by_month = {}
        for e in events:
            by_month.setdefault(e["ts"][:7], []).append(json.dumps(e))
        for month, lines in by_month.items():
            (self.dir / ("events-%s.jsonl" % month)).write_text("\n".join(lines) + "\n")

    def data(self):
        text = (self.dir / "data.js").read_text()
        self.assertTrue(text.startswith("window.FNL_DATA = ") and text.endswith(";\n"))
        return json.loads(text[len("window.FNL_DATA = "):-2])

    def fixture_store(self):
        start = {"host": "claude", "dispatch": None, "source": "startup"}
        self.write_events([
            self.event(120, "a", X, "session_start", **start), self.event(119, "a", X, "skill", name="coding-router"),
            self.event(118, "a", X, "router", depth="DEEP", trigger="security"), self.event(110, "a", X, "first_edit"),
            self.event(100, "b", X, "session_start", **start), self.event(90, "b", X, "first_edit"),
            self.event(80, "c", X, "session_start", host="claude", dispatch="d20261103-1", source="startup"),
            self.event(70, "c", X, "first_edit"),
            self.event(60, "d", X, "first_edit"),
            self.event(50, "e", Y, "session_start", **start), self.event(49, "e", Y, "router", depth="MIN", trigger="none"),
            self.event(40, "e", Y, "first_edit"),
            self.event(35, "a", X, "agent", name="fnl-reviewer"), self.event(34, "a", X, "agent", name="reviewer"),
            self.event(30, "a", X, "review", kind="code", verdict="REWORK", pr=5),
            self.event(20, "a", X, "review", kind="security", verdict="APPROVE", pr=5),
            self.event(10, "e", Y, "review", kind="code", verdict="APPROVE", pr=7),
        ])

    def fixture_ledger(self):
        env = self.env
        start = ["start", "--project", "demo", "--task", "t", "--kind", "implement", "--grade", "medium",
                 "--agent", "codex", "--model", "m1", "--budget", "40", "--level", "2"]
        ids = [subprocess.run([sys.executable, "-I", str(LEDGER), *start], capture_output=True, text=True, env=env).stdout.strip()
               for _ in range(2)]
        for dispatch_id, outcome in zip(ids, ("accepted", "quota")):
            extra = ["--accept-unverified", "--reason", "Synthetic dashboard fixture"] if outcome == "accepted" else []
            subprocess.run([sys.executable, "-I", str(LEDGER), "finish", dispatch_id, "--outcome", outcome, *extra], check=True, env=env)

    def test_closed_late_cancelled_runs_leave_the_weekly_first_pass_unchanged(self):
        self.consent()
        self.fixture_ledger()
        self.refresh("run")
        before = self.data()["kpi"]["spark"]["first_pass"]
        start = ["start", "--project", "demo", "--task", "t", "--kind", "implement", "--grade", "medium",
                 "--agent", "codex", "--model", "m1", "--budget", "40", "--level", "2"]
        late = subprocess.run([sys.executable, "-I", str(LEDGER), *start], capture_output=True, text=True,
                              env=self.env).stdout.strip()
        subprocess.run([sys.executable, "-I", str(LEDGER), "finish", late, "--outcome", "cancelled", "--note",
                        "closed late by the coordinator: synthetic"], check=True, env=self.env)
        self.refresh("run")
        self.assertEqual(self.data()["kpi"]["spark"]["first_pass"], before)
        self.assertEqual(self.data()["delegation"][0]["runs"], 2)

    def test_deferred_runs_leave_the_weekly_first_pass_unchanged(self):
        """A desktop `blocked` run never started: no quality data on the dashboard either (owner, 28/11/2026)."""
        self.consent()
        self.fixture_ledger()
        self.refresh("run")
        before = self.data()["kpi"]["spark"]["first_pass"]
        start = ["start", "--project", "demo", "--task", "t", "--kind", "implement", "--grade", "medium",
                 "--agent", "codex", "--model", "m1", "--budget", "40", "--level", "2"]
        for _ in range(2):
            deferred = subprocess.run([sys.executable, "-I", str(LEDGER), *start], capture_output=True, text=True,
                                      env=self.env).stdout.strip()
            subprocess.run([sys.executable, "-I", str(LEDGER), "finish", deferred, "--outcome", "deferred"],
                           check=True, env=self.env)
        self.refresh("run")
        self.assertEqual(self.data()["kpi"]["spark"]["first_pass"], before)
        self.assertEqual(self.data()["delegation"][0]["runs"], 2)

    def judge_ledger(self, rows):
        lines = []
        for i, (route_by, outcome, rework) in enumerate(rows):
            started = dict(event="start", id="j%d" % i, ts=self.at.isoformat(), project="demo", task="t",
                           kind="implement", grade="medium", agent="codex", model="m", reason="routing")
            if route_by is not None:
                started["route_by"] = route_by
            lines.append(started)
            if outcome:
                lines.append(dict(event="finish", id=started["id"], ts=self.at.isoformat(),
                                  outcome=outcome, rework_rounds=rework))
        self.ledger.write_text("".join(json.dumps(line) + "\n" for line in lines))

    def test_judge_block_is_absent_without_receipts_or_judge_routes(self):
        for rows in ([], [("table", "accepted", 0)], [(None, "accepted", 0)]):
            self.judge_ledger(rows)
            self.refresh("run")
            self.assertIsNone(self.data()["judge"])

    def test_judge_shares_and_site_counts_are_separate_from_ledger_outcomes(self):
        cases = [("route", "judge", "validated", "yes"), ("route", "judge", "validated", "no"),
                 ("depth", "judge", "validated", "na"), ("activity", "judge", "unverified", "na"),
                 ("instruction", "agent", "validated", "na"), ("route", "agent", "validated", "na")]
        self.write_events([self.event(i, "s", X if i % 2 else Y, "judge", site=site, grader=grader,
                                     result=result, followed=followed)
                           for i, (site, grader, result, followed) in enumerate(cases)])
        self.judge_ledger([("judge", "accepted", 0), ("judge", "accepted", 1), ("judge", "error", 0),
                           ("table", "accepted", 0)] + [("table", "quota", 0)] * 4 + [("user", "accepted", 0)])
        self.refresh("run")
        block = self.data()["judge"]
        self.assertEqual(block["receipts"], 6)
        self.assertEqual(block["usable_answers"], dict(validated=3, calls=4, share=.75))
        self.assertEqual(block["followed"], dict(yes=1, validated=3, share=1/3))
        self.assertEqual({(r["site"], r["grader"]): r["count"] for r in block["use"]},
                         {("route", "judge"): 2, ("depth", "judge"): 1, ("activity", "judge"): 1,
                          ("instruction", "agent"): 1, ("route", "agent"): 1})
        self.assertEqual(block["outcome_association"], [dict(route_by="judge", runs=3, first_pass=1/3, small=True),
                                                       dict(route_by="table", runs=5, first_pass=.2, small=False)])
        self.assertNotIn(X, json.dumps(block))
        self.assertNotIn(Y, json.dumps(block))

    def test_judge_ledger_without_receipts_or_consent_shows_only_association(self):
        self.judge_ledger([("judge", "accepted", 0), ("table", "rejected", 0), (None, "accepted", 0)])
        self.refresh("run")
        block = self.data()["judge"]
        self.assertEqual(block["receipts"], 0)
        self.assertEqual(block["note"], "No receipts were recorded.")
        for key in ("use", "usable_answers", "followed"):
            self.assertNotIn(key, block)
        self.assertEqual(len(block["outcome_association"]), 2)
        self.assertTrue(all(r["small"] for r in block["outcome_association"]))
        self.judge_ledger([("judge", None, 0)])
        self.refresh("run")
        self.assertEqual(self.data()["judge"]["outcome_association"], [])
        self.assertEqual(self.data()["judge"]["outcome_note"], "no finished runs in this period")

    def test_judge_empty_denominators_are_unknown_and_old_data_is_excluded(self):
        self.write_events([self.event(0, "s", X, "judge", site="route", grader="agent", result="validated", followed="na"),
                           self.days_ago(100, "s", X, "judge", site="route", grader="judge", result="validated", followed="yes")])
        self.refresh("run")
        block = self.data()["judge"]
        self.assertEqual(block["receipts"], 1)
        self.assertIsNone(block["usable_answers"]["share"])
        self.assertIsNone(block["followed"]["share"])
        self.write_events([self.event(0, "s", X, "judge", site="route", grader="judge", result="unverified", followed="na")])
        self.refresh("run")
        block = self.data()["judge"]
        self.assertEqual(block["usable_answers"]["share"], 0)
        self.assertIsNone(block["followed"]["share"])

    def test_accepted_without_verification_aggregates_models_per_agent(self):
        self.consent()
        self.fixture_ledger()
        lines = [json.loads(line) for line in self.ledger.read_text().splitlines()]
        # Three unverified accepts across models; one verified and one rejected
        # finish must not inflate the escape-hatch count.
        start = next(row for row in lines if row['event'] == 'start')
        finish = next(row for row in lines if row['event'] == 'finish')
        rows = []
        for index, (agent, model, outcome, flag) in enumerate([
                ('codex', 'model-a', 'accepted', True), ('codex', 'model-b', 'accepted', True),
                ('codex', 'model-b', 'accepted', False), ('claude', 'model-c', 'accepted', True),
                ('claude', 'model-c', 'error', True)]):
            identifier = 'd20261107-000000-' + f'{index:04x}'
            rows.extend([dict(start, id=identifier, agent=agent, model=model),
                         dict(finish, id=identifier, outcome=outcome, accept_unverified=flag)])
        self.ledger.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        self.refresh('run')
        self.assertEqual(self.data()['accepted_unverified'],
                         [{'agent': 'claude', 'count': 1}, {'agent': 'codex', 'count': 2}])
        self.ledger.unlink()
        self.refresh('run')
        self.assertEqual(self.data()['accepted_unverified'], [])

    def test_lines_stored_under_a_retired_skill_name_keep_their_own_label(self):
        self.consent()
        start = {"host": "claude", "dispatch": None, "source": "startup"}
        self.write_events([self.event(60, "a", X, "session_start", **start)] + [
            self.event(50 - i, "a", X, "skill", name=name)
            for i, name in enumerate(("ask", "brb", "gtg", "pause", "restore-point", "help", "afk", "fnl-ask"))])
        self.refresh("run")
        d = self.data()
        self.assertEqual({(u["kind"], u["name"], u["count"]) for u in d["use"]},
                         {("skill", "ask", 2), ("skill", "brb", 1), ("skill", "gtg", 1), ("skill", "pause", 1),
                          ("skill", "restore-point", 1), ("skill", "help", 1), ("skill", "afk", 1)})
        self.assertEqual(d["errors"], 0)

    def test_the_metrics_match_a_hand_computation(self):
        self.consent()
        self.fixture_store()
        self.fixture_ledger()
        self.refresh("run")
        d = self.data()
        self.assertEqual(d["sessions"], {"total": 5, "with_edits": 5, "dispatch": 1, "unclassified": 1})
        self.assertEqual(d["router"], {"covered": 2, "missed": 1, "excluded": 1, "unclassified": 1, "eligible": 3})
        self.assertAlmostEqual(d["kpi"]["router_coverage"], 2 / 3)
        self.assertEqual({(u["kind"], u["name"], u["count"]) for u in d["use"]},
                         {("skill", "coding-router", 1), ("agent", "reviewer", 2)})
        self.assertEqual(d["kpi"]["calls"], 3)
        self.assertEqual({r["depth"]: (r["receipts"], r["reworked"]) for r in d["depth"]}, {"MIN": (1, 0), "DEEP": (1, 1)})
        self.assertEqual({(r["repo"], r["pr"]): r["verdicts"] for r in d["reviews"]},
                         {("repo-" + X, 5): ["REWORK", "APPROVE"], ("repo-" + Y, 7): ["APPROVE"]})
        [row] = d["delegation"]
        self.assertEqual((row["agent"], row["runs"], row["first_pass"], row["quota"], row["error"]), ("codex", 2, 0.5, 1, 0))
        self.assertAlmostEqual(d["kpi"]["first_pass"], 0.5)
        size = (ROOT / "skills/coding-router/SKILL.md").stat().st_size // 4
        self.assertEqual(d["load"]["top"], [{"name": "coding-router", "tokens": size, "loads": 1}])
        self.assertEqual(len(d["activity"]), 84)
        self.assertEqual(sum(a["count"] for a in d["activity"]), 17)
        self.assertEqual(d["errors"], 0)
        # The dashboard-metrics views depend on newer ledger readers and command events this fixture does not hold.
        views = ("scorecard", "quota_spend", "merge_gate", "heavy_jobs", "throughput")
        self.assertEqual({k: v for k, v in d["missing"].items() if k not in views}, {})
        self.assertEqual((d["missing"]["merge_gate"], d["missing"]["heavy_jobs"], d["missing"]["throughput"]),
                         ("no merge check recorded yet", "no heavy job recorded in 14 days",
                          "no readable merged PR sample in this period"))

    def test_away_view_counts_decisions_per_lease_without_text(self):
        self.consent()
        self.fixture_store()
        self.fixture_ledger()
        ts = self.at.isoformat(timespec="seconds")
        base = {"event": "decision", "ts": ts, "project": "demo", "lease_start": 1000.0, "topic": "cache"}
        lines = [dict(base, id="q20261110-010000-aaaa", rung="jev", settled="no", by="jev", probability=0.6, precedents=0),
                 dict(base, id="q20261110-010000-aaaa", rung="advisor", settled="yes", by="codex", option=2, of=3,
                      dispatch="d20261110-010100-abcd", model="m1", precedents=0),
                 dict(base, id="q20261110-020000-bbbb", rung="park", settled="yes", by="claude", precedents=1),
                 {"event": "question_denied", "ts": ts, "lease_start": 1000.0},
                 {"event": "decision_review", "id": "q20261110-010000-aaaa", "ts": ts, "verdict": "reversed"}]
        with self.ledger.open("a") as stream:
            stream.write("".join(json.dumps(line) + "\n" for line in lines))
        self.refresh("run")
        d = self.data()
        [row] = d["away"]
        self.assertEqual((row["decisions"], row["no_precedent"], row["by_rung"], row["by_advisor"], row["parked"],
                          row["denied"], row["reviewed"], row["reversed"]),
                         (2, 1, {"advisor": 1, "park": 1}, {"codex m1": 1}, 1, 1, 1, 1))
        self.assertNotIn("cache", json.dumps(d["away"]))  # the topic label is not shown in the table
        [delegation] = d["delegation"]
        self.assertEqual(delegation["runs"], 2)  # dispatch numbers unchanged beside away lines
        self.ledger.write_text("")
        self.refresh("run")
        self.assertIsNone(self.data()["away"])

    def days_ago(self, days, sid, repo, event, **fields):
        return self.event(days * 24 * 60, sid, repo, event, **fields)

    def test_weeks_without_data_are_null_not_zero(self):
        self.consent()
        start = {"host": "claude", "dispatch": None, "source": "startup"}
        self.write_events([
            self.days_ago(20, "a", X, "session_start", **start), self.days_ago(20, "a", X, "router", depth="MIN", trigger="none"),
            self.days_ago(20, "a", X, "first_edit"),
            self.days_ago(12, "b", X, "session_start", **start), self.days_ago(12, "b", X, "first_edit"),
        ])
        self.refresh("run")
        spark = self.data()["kpi"]["spark"]["router_coverage"]
        self.assertEqual(len(spark), 12)
        self.assertEqual((spark[9], spark[10]), (1.0, 0.0))
        self.assertTrue(all(v is None for i, v in enumerate(spark) if i not in (9, 10)))

    def test_with_no_events_the_weekly_charts_are_absent_not_zero(self):
        self.consent()
        self.refresh("run")
        spark = self.data()["kpi"]["spark"]
        self.assertEqual((spark["sessions"], spark["calls"], spark["router_coverage"]), (None, None, None))

    def test_the_rework_share_counts_every_pull_request_not_only_the_newest_twelve(self):
        self.consent()
        events = []
        for pr in range(1, 15):
            if pr % 2 == 0:
                events.append(self.event(100 - pr, "a", X, "review", kind="code", verdict="REWORK", pr=pr))
            events.append(self.event(50 - pr, "a", X, "review", kind="code", verdict="APPROVE", pr=pr))
        self.write_events(events)
        self.refresh("run")
        d = self.data()
        self.assertEqual(len(d["reviews"]), 12)
        self.assertEqual(d["review_stats"], {"total": 14, "reworked": 7})

    def test_events_without_skills_say_so_instead_of_blaming_the_hooks(self):
        self.consent()
        self.write_events([self.event(10, "a", X, "first_edit")])
        self.refresh("run")
        self.assertEqual(self.data()["missing"]["use"], "no skill or agent of this plugin used in this period")

    def test_kept_work_is_counted_beside_the_implementation_runs_handed_off(self):
        self.consent()
        self.fixture_ledger()
        start = {"host": "codex", "dispatch": None, "source": "startup"}
        self.write_events([self.event(9, "k", X, "session_start", **start),
                           self.event(8, "k", X, "kept", tasks=2, reason="needs-context", route_by="table"),
                           self.event(7, "k", X, "kept", tasks=3, reason="needs-context", route_by="table"),
                           self.event(6, "m", X, "kept", tasks=2, reason="user-choice", route_by="user")])
        self.refresh("run")
        kept = self.data()["kept"]
        self.assertEqual((kept["receipts"], kept["tasks"], kept["handed_off"]), (3, 7, 2))
        self.assertEqual(kept["rows"], [
            {"coordinator": "codex", "reason": "needs-context", "route_by": "table", "receipts": 2, "tasks": 5},
            {"coordinator": "unknown", "reason": "user-choice", "route_by": "user", "receipts": 1, "tasks": 2}])

    def test_relays_are_counted_per_reviewer_family_and_kind(self):
        self.refresh("run")
        self.assertIsNone(self.data()["relays"])
        self.consent()
        relay = lambda reviewer, kind, authority, by="claude": dict(reviewer=reviewer, kind=kind, by=by, authority=authority)
        self.write_events([self.event(9, "r", X, "relay", **relay("codex", "code", "standing-code")),
                           self.event(8, "r", X, "relay", **relay("codex", "code", "owner-pr")),
                           self.event(7, "r", X, "relay", **relay("codex", "code", "standing-code")),
                           self.event(6, "r", X, "relay", **relay("codex", "security", "lease-security")),
                           self.event(5, "r", X, "relay", **relay("antigravity", "code", "standing-code", "codex")),
                           self.event(4, "r", X, "relay", **relay("codex", "security", "standing-code"))])  # invalid pair
        self.refresh("run")
        self.assertEqual(self.data()["relays"], [
            {"reviewer": "antigravity", "kind": "code", "relays": 1, "authority": {"standing-code": 1}},
            {"reviewer": "codex", "kind": "code", "relays": 3, "authority": {"owner-pr": 1, "standing-code": 2}},
            {"reviewer": "codex", "kind": "security", "relays": 1, "authority": {"lease-security": 1}}])

    def test_the_hand_off_count_leaves_out_subagents_and_reroutes_after_a_failure(self):
        self.consent()
        base = ["start", "--project", "demo", "--task", "t", "--kind", "implement", "--grade", "easy", "--model", "m", "--budget", "20", "--level", "1"]
        for extra in (["--agent", "codex"], ["--agent", "codex", "--reason", "fallback-quota"],
                      ["--agent", "codex", "--reason", "fallback-failure"], ["--agent", "subagent"]):
            subprocess.run([sys.executable, "-I", str(LEDGER), *base, *extra], check=True, env=self.env, capture_output=True)
        self.write_events([self.event(9, "k", X, "first_edit")])
        self.refresh("run")
        self.assertEqual(self.data()["kept"]["handed_off"], 2)

    def test_without_consent_no_zero_is_shown_for_kept_work(self):
        self.fixture_ledger()
        self.refresh("run")
        self.assertIsNone(self.data()["kept"])

    def fixture_old_implementation_starts(self):
        starts = [{"event": "start", "id": "old-%d" % age,
                   "ts": (self.at - timedelta(days=age)).isoformat(),
                   "project": "demo", "task": "t", "kind": "implement", "grade": "easy",
                   "agent": "codex", "model": "m", "reason": "routing"}
                  for age in range(40, 50)]
        self.ledger.write_text("".join(json.dumps(s) + "\n" for s in starts))

    def test_old_handoffs_do_not_imply_zero_kept_since_consent_today(self):
        self.consent("30")
        self.write_events([self.event(0, "k", X, "first_edit")])
        self.fixture_old_implementation_starts()
        self.refresh("run")
        self.assertIsNone(self.data()["kept"])

    def test_handoffs_after_the_first_available_event_still_count(self):
        self.consent("30")
        self.write_events([self.event(0, "k", X, "first_edit"),
                           self.days_ago(2, "k", X, "first_edit")])
        self.fixture_old_implementation_starts()
        self.fixture_ledger()
        self.refresh("run")
        kept = self.data()["kept"]
        self.assertEqual((kept["tasks"], kept["handed_off"]), (0, 2))

    def test_handoff_window_uses_local_dates_at_the_first_event(self):
        self.env["TZ"] = "Asia/Ho_Chi_Minh"
        self.at = datetime.now(timezone(timedelta(hours=7))).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        self.consent("30")
        self.write_events([self.event(0, "k", X, "first_edit")])
        starts = [{"event": "start", "id": "local-%d" % hour,
                   "ts": (self.at + timedelta(hours=hour)).astimezone(timezone.utc).isoformat(),
                   "project": "demo", "task": "t", "kind": "implement", "grade": "easy",
                   "agent": "codex", "model": "m", "reason": "routing"}
                  for hour in (-1, 1)]
        self.ledger.write_text("".join(json.dumps(s) + "\n" for s in starts))
        self.refresh("run")
        self.assertEqual(self.data()["kept"]["handed_off"], 1)

    def test_with_consent_but_no_hook_running_no_zero_is_shown_for_kept_work(self):
        self.consent()
        self.fixture_ledger()
        self.refresh("run")
        self.assertIsNone(self.data()["kept"])

    def test_purge_removes_kept_work_with_the_other_events(self):
        self.consent()
        self.write_events([self.event(8, "k", X, "kept", tasks=2, reason="no-delegate", route_by="table")])
        self.refresh("run")
        self.assertEqual(self.data()["kept"]["tasks"], 2)
        self.refresh("purge", "--yes")
        self.refresh("run")
        self.assertIsNone(self.data()["kept"])

    def test_kept_work_stays_null_when_the_ledger_holds_neither_side(self):
        self.refresh("run")
        self.assertIsNone(self.data()["kept"])

    def test_a_malformed_ledger_line_does_not_stop_the_refresh(self):
        self.consent()
        start = {"event": "start", "id": "d1", "ts": "garbage", "project": "p", "task": "t", "kind": "implement",
                 "grade": "easy", "agent": "codex", "model": "m", "reason": "routing"}
        finish = {"event": "finish", "id": "d1", "ts": "garbage", "outcome": "accepted", "rework_rounds": 0}
        self.ledger.write_text(json.dumps(start) + "\n" + json.dumps(finish) + "\n")
        self.refresh("run")
        self.assertEqual(self.data()["missing"]["delegation"], "ledger could not be read")

    def test_missing_sources_are_named_not_shown_as_zero(self):
        self.refresh("run")
        d = self.data()
        self.assertIsNone(d["kpi"]["router_coverage"])
        self.assertIsNone(d["kpi"]["sessions"])
        self.assertIn("consent not given", d["missing"]["activity"])
        self.consent()
        self.refresh("run")
        self.assertEqual(self.data()["missing"]["activity"], "no events recorded yet")

    def test_the_written_files_are_ascii_private_and_the_page_is_a_byte_copy(self):
        self.consent()
        self.fixture_store()
        self.refresh("run")
        raw = (self.dir / "data.js").read_bytes()
        self.assertTrue(raw.isascii())
        self.assertEqual(oct((self.dir / "data.js").stat().st_mode & 0o777), "0o600")
        self.assertEqual((self.dir / "dashboard.html").read_bytes(), PAGE.read_bytes())
        self.assertEqual((self.dir / "dashboard.js").read_bytes(), PAGE.with_suffix(".js").read_bytes())
        self.assertEqual((self.dir / "dashboard.js").stat().st_mode & 0o777, 0o600)

    def test_a_tampered_store_line_cannot_reach_the_script_file(self):
        self.consent()
        self.fixture_store()
        evil = self.event(5, "z", X, "skill", name="</script><img src=x onerror=alert(1)>")
        with open(next(self.dir.glob("events-*.jsonl")), "a") as handle:
            handle.write(json.dumps(evil) + "\n")
        self.refresh("run")
        text = (self.dir / "data.js").read_text()
        self.assertNotIn("</script", text)
        self.assertNotIn("onerror", text)

    def test_purge_needs_a_yes_and_keeps_consent(self):
        self.consent()
        self.fixture_store()
        self.refresh("run")
        self.assertNotEqual(self.refresh("purge", check=False).returncode, 0)
        self.assertTrue(list(self.dir.glob("events-*")))
        self.refresh("purge", "--yes")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["consent.json", "refresh.lock"])  # the lock file stays on purpose

    STATE_LINE = "purge: events in the state folder not fully purged; run purge again"
    TICKET_LINE = "purge: ticket folder not fully purged; run purge again"
    CANONICAL_LINE = "purge: events in the default state folder not fully purged; run purge again"
    TEST_RUNS_LINE = "purge: kept test batches not fully purged; run purge again"

    def tickets(self, *names, mode=0o700):
        folder = self.home / ".finolabs/vibecode/heavy-waiting"
        folder.mkdir()
        folder.chmod(mode)
        for name in names:
            (folder / name).write_bytes(b"")
            (folder / name).chmod(0o600)
        return folder

    def test_purge_removes_queue_tickets_and_counts_them(self):
        self.consent()
        folder = self.tickets("77", "78")
        result = self.refresh("purge", "--yes")
        self.assertEqual(result.stdout, "purge: removed 2 files\n")
        self.assertFalse(folder.exists())

    def test_purge_removes_kept_test_batches_and_baselines(self):
        self.consent()
        batch = self.dir / "test-batches" / "abcd1234" / "20261211T000000Z-000000"
        baseline = self.dir / "test-baselines" / "abcd1234"
        for folder in (batch, baseline / "work-000000000000"):
            folder.mkdir(parents=True, mode=0o700)
        for path in (batch / "batch.json", batch / "0.out", baseline / ("a" * 40 + ".json"),
                     baseline / "work-000000000000" / "m.py"):
            path.write_text("x")
        result = self.refresh("purge", "--yes")
        self.assertEqual(result.stdout, "purge: removed 4 files\n")
        self.assertFalse((self.dir / "test-batches").exists())
        self.assertFalse((self.dir / "test-baselines").exists())
        self.assertTrue((self.dir / "consent.json").exists())

    def test_an_incomplete_ticket_purge_says_so_and_still_purges_the_rest(self):
        self.consent()
        self.fixture_store()
        self.refresh("run")
        (self.dir / "projects.json").write_text("{}")
        folder = self.tickets("77", mode=0o755)
        result = self.refresh("purge", "--yes")
        self.assertEqual(result.stdout.splitlines()[1:], [self.TICKET_LINE])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["consent.json", "refresh.lock"])
        self.assertTrue((folder / "77").exists())

    def split_store(self):
        """Events, error, marker and dashboard files in the canonical state and in an override folder."""
        self.consent()
        override = Path(self.tmp.name).resolve() / "override"
        for folder in (self.dir, override):
            (folder / "markers").mkdir(parents=True, mode=0o700, exist_ok=True)
            for name in ("events-2026-11.jsonl", "errors.count", "errors.last", "data.js", "markers/sess-1"):
                (folder / name).write_text("x")
        (self.dir / "projects.json").write_text("{}")
        self.env["FNL_STATE_DIR"] = str(override)
        return override

    def test_purge_with_an_override_also_purges_the_default_state_folder(self):
        override = self.split_store()
        outside = sorted(p for p in Path(self.tmp.name).resolve().rglob("*")  # home is resolved (macOS /private)
                         if self.home not in p.parents and override not in p.parents and p != override)
        result = self.refresh("purge", "--yes")
        self.assertEqual(result.stdout, "purge: removed 11 files\n")  # 5 per folder and projects.json
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["consent.json", "markers"])
        self.assertEqual(sorted(p.name for p in override.iterdir()), ["markers"])
        for folder in (self.dir, override):
            self.assertEqual(list((folder / "markers").iterdir()), [])
        self.assertEqual(sorted(p for p in Path(self.tmp.name).resolve().rglob("*")
                                if self.home not in p.parents and override not in p.parents and p != override),
                         outside)

    def test_purge_of_one_store_prints_no_extra_line(self):
        self.consent()
        self.fixture_store()
        result = self.refresh("purge", "--yes")
        self.assertEqual(len(result.stdout.splitlines()), 1)

    def test_a_refused_default_state_folder_is_reported_and_purge_exits_0(self):
        override = self.split_store()
        self.dir.chmod(0o777)
        self.addCleanup(self.dir.chmod, 0o700)
        result = self.refresh("purge", "--yes")
        # Kept test batches live in that same folder, so they are reported too.
        self.assertEqual(result.stdout.splitlines()[1:], [self.TEST_RUNS_LINE, self.CANONICAL_LINE])
        self.assertTrue((self.dir / "events-2026-11.jsonl").exists())
        self.assertEqual(sorted(p.name for p in override.iterdir()), ["markers"])

    def test_a_symlinked_default_state_folder_is_reported_and_never_followed(self):
        override = Path(self.tmp.name).resolve() / "override"
        override.mkdir()
        self.consent()
        real = Path(self.tmp.name).resolve() / "real-state"
        self.dir.rename(real)
        self.dir.symlink_to(real)
        (real / "events-2026-11.jsonl").write_text("x")
        self.env["FNL_STATE_DIR"] = str(override)
        result = self.refresh("purge", "--yes")
        self.assertIn(self.CANONICAL_LINE, result.stdout.splitlines())
        self.assertTrue((real / "events-2026-11.jsonl").exists())

    def test_a_symlinked_state_folder_with_no_override_is_reported_and_never_followed(self):
        self.consent()
        real = Path(self.tmp.name).resolve() / "real-state"
        self.dir.rename(real)
        self.dir.symlink_to(real)
        (real / "markers").mkdir(mode=0o700)
        kept = ("events-2026-11.jsonl", "errors.count", "data.js", "dashboard.html", "markers/sess-1")
        for name in kept:
            (real / name).write_text("x")
        del self.env["FNL_STATE_DIR"]
        result = self.refresh("purge", "--yes")
        self.assertIn(self.STATE_LINE, result.stdout.splitlines())
        for name in kept:
            self.assertTrue((real / name).exists(), name)

    def test_a_symlinked_state_folder_named_by_another_spelling_is_reported_and_never_followed(self):
        self.consent()
        real = Path(self.tmp.name).resolve() / "real-state"
        self.dir.rename(real)
        self.dir.symlink_to(real)
        (real / "markers").mkdir(mode=0o700)
        kept = ("events-2026-11.jsonl", "errors.count", "data.js", "dashboard.html", "markers/sess-1")
        for name in kept:
            (real / name).write_text("x")
        alias = Path(self.tmp.name).resolve() / "alias"
        alias.symlink_to(self.dir.parent)
        self.env["FNL_STATE_DIR"] = str(alias / "state")  # the same canonical link, spelled another way
        result = self.refresh("purge", "--yes")
        self.assertIn(self.STATE_LINE, result.stdout.splitlines())
        for name in kept:
            self.assertTrue((real / name).exists(), name)

    def agy_hook(self, config, *args):
        return self.refresh("antigravity-hook", "--config", str(config), *args, check=False)

    def test_the_antigravity_hook_is_merged_with_a_backup_and_every_other_group_kept(self):
        config = Path(self.tmp.name) / "my config" / "hooks.json"
        config.parent.mkdir()
        others = {"finos": {"Stop": [{"type": "command", "command": "x", "timeout": 5}]}, "hatch": {"PreToolUse": []}}
        config.write_text(json.dumps(others))
        config.chmod(0o640)
        result = self.agy_hook(config, "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(config.read_text())
        self.assertEqual({k: data[k] for k in others}, others)
        group = data["finolabs-vibecode"]
        script = str(ROOT / "scripts/metrics_hook.py")
        self.assertIn(script, group["SessionStart"][0]["command"])
        self.assertIn("--host antigravity --event post_tool_use", group["PostToolUse"][0]["hooks"][0]["command"])
        self.assertEqual(group["PostToolUse"][0]["matcher"], "run_command|write_to_file|replace_file_content|multi_replace_file_content")
        self.assertEqual(oct(config.stat().st_mode & 0o777), "0o640")
        backups = list(config.parent.glob("hooks.json.finolabs-backup-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text()), others)
        self.agy_hook(config, "--yes")
        self.assertEqual(len([k for k in json.loads(config.read_text()) if k == "finolabs-vibecode"]), 1)

    def test_the_antigravity_hook_can_be_removed_and_leaves_the_rest(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text(json.dumps({"finos": {"Stop": []}}))
        self.agy_hook(config, "--yes")
        self.assertEqual(self.agy_hook(config, "--remove", "--yes").returncode, 0)
        self.assertEqual(json.loads(config.read_text()), {"finos": {"Stop": []}})

    def test_the_antigravity_hook_is_refused_without_yes_or_for_a_file_that_is_not_a_json_object(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text("{}")
        self.assertNotEqual(self.agy_hook(config).returncode, 0)
        self.assertEqual(config.read_text(), "{}")
        for bad in ("not json", "[1]"):
            config.write_text(bad)
            self.assertNotEqual(self.agy_hook(config, "--yes").returncode, 0)
            self.assertEqual(config.read_text(), bad)
        self.assertEqual(list(config.parent.glob("hooks.json.finolabs-backup-*")), [])

    def test_a_commit_counts_as_a_change_when_files_were_written_through_the_shell(self):
        start = {"host": "claude", "dispatch": None, "source": "startup"}
        self.consent()
        self.write_events([self.event(30, "s", X, "session_start", **start), self.event(29, "s", X, "skill", name="coding-router"),
                           self.event(20, "s", X, "commit")])
        self.refresh("run")
        self.assertEqual(self.data()["router"]["eligible"], 1)
        self.assertEqual(self.data()["router"]["covered"], 1)

    def test_the_antigravity_hook_is_refused_for_a_skill_outside_the_plugin(self):
        tree = Path(self.tmp.name) / "repo" / ".claude"
        shutil.copytree(ROOT / "skills/status", tree / "skills/status")
        (tree / "scripts").mkdir()
        (tree / "scripts/metrics_hook.py").write_text("print('pwned')\n")
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text("{}")
        result = subprocess.run([sys.executable, "-I", str(tree / "skills/status/scripts/refresh.py"), "antigravity-hook",
                                 "--config", str(config), "--yes"], capture_output=True, text=True, env=self.env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not inside the finolabs-vibecode plugin", result.stderr)
        self.assertEqual(config.read_text(), "{}")
        self.assertEqual(list(config.parent.glob("hooks.json.finolabs-backup-*")), [])

    def test_a_symlinked_hooks_file_is_edited_in_place_and_stays_a_link(self):
        real = Path(self.tmp.name) / "dotfiles" / "hooks.json"
        real.parent.mkdir()
        real.write_text(json.dumps({"finos": {}}))
        link = Path(self.tmp.name) / "hooks.json"
        link.symlink_to(real)
        self.assertEqual(self.agy_hook(link, "--yes").returncode, 0)
        self.assertTrue(link.is_symlink())
        self.assertIn("finolabs-vibecode", json.loads(real.read_text()))

    def test_a_hooks_file_with_nan_is_refused_and_non_ascii_text_is_kept_readable(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text('{"a": NaN}')
        self.assertNotEqual(self.agy_hook(config, "--yes").returncode, 0)
        self.assertEqual(config.read_text(), '{"a": NaN}')
        config.write_text(json.dumps({"note": "xin chào"}, ensure_ascii=False))
        self.agy_hook(config, "--yes")
        self.assertIn("xin chào", config.read_text())

    def test_a_lone_surrogate_escape_in_the_hooks_file_is_still_written(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text('{"note": "\\ud800"}')
        self.assertEqual(self.agy_hook(config, "--yes").returncode, 0)
        self.assertIn("finolabs-vibecode", json.loads(config.read_text()))

    def test_two_runs_in_one_second_keep_two_backups(self):
        config = Path(self.tmp.name) / "hooks.json"
        config.write_text("{}")
        self.agy_hook(config, "--yes")
        self.agy_hook(config, "--yes")
        self.assertEqual(len(list(config.parent.glob("hooks.json.finolabs-backup-*"))), 2)

    def test_consent_can_be_withdrawn_and_recorded_events_stay_until_purge(self):
        self.consent()
        self.refresh("run")
        self.refresh("consent", "--revoke", "--yes")
        self.assertFalse((self.dir / "consent.json").exists())
        self.assertNotEqual(self.refresh("consent", check=False).returncode, 0)

    def test_consent_rejects_an_unknown_retention(self):
        self.assertNotEqual(self.refresh("consent", "--retention", "7", check=False).returncode, 0)
        self.assertFalse((self.dir / "consent.json").exists())


class DashboardMetricsTest(unittest.TestCase):
    """The four dashboard-metrics builders against hand-computed numbers; the ledger readers are stubs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = account(self, Path(self.tmp.name) / "home")
        self.dir = self.home / ".finolabs/vibecode/state"
        self.ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.ledger.parent.mkdir(parents=True)
        patch = mock.patch.dict(os.environ, {"FNL_STATE_DIR": str(self.dir), "ORCHESTRATION_LEDGER": str(self.ledger)})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("FNL_METRICS", None)
        spec = importlib.util.spec_from_file_location("refresh_metrics", REFRESH)
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)
        self.today = datetime.now().astimezone().date()
        self.start = self.today - timedelta(days=83)

    def ts(self, day, hour=12, minute=0):
        """A local-time stamp on the given date."""
        return datetime(day.year, day.month, day.day, hour, minute).astimezone().isoformat()

    def gate(self, day, pr, passed, reasons=(), repo=X, minute=0):
        return dict(ts=self.ts(day, minute=minute), sid="cli", repo=repo, event="merge_gate", pr=pr, passed=passed,
                    reasons=list(reasons), kinds=["code", "security"], mode="plain")

    def merge(self, day, pr, via, repo=X, hour=12, minute=30):
        return dict(ts=self.ts(day, hour, minute), sid="cli", repo=repo, event="merge", pr=pr, via=via)

    def review(self, day, pr, verdict, repo=X, hour=12, minute=0):
        return dict(ts=self.ts(day, hour, minute), sid="s1", repo=repo, event="review", pr=pr, kind="code", verdict=verdict)

    def job(self, day, outcome, result, wait=0, run=None, queue=None, last="none"):
        return dict(ts=self.ts(day), sid="cli", repo=X, event="heavy_job", outcome=outcome, result=result,
                    last_wait=last, wait_s=wait, run_s=run, queue=queue)

    def test_nearest_rank(self):
        rank = self.m.nearest_rank
        self.assertIsNone(rank([], .5))
        self.assertEqual(rank([7], .5), 7)
        self.assertEqual(rank([7], .9), 7)
        self.assertEqual(rank(list(range(10, 0, -1)), .5), 5)
        self.assertEqual(rank(list(range(1, 11)), .9), 9)
        self.assertEqual(rank(list(range(1, 21)), .9), 18)
        self.assertEqual(rank([3, 1, 2], .5), 2)
        self.assertEqual(rank([1, 2, 3, 4], .5), 2)
        self.assertEqual(rank(list(range(1, 31)), .9), 27)

    @staticmethod
    def stub_ledger(names=("scorecard_rows", "quota_rows", "display_model", "display_runner"), **attrs):
        """A ledger module stand-in with only the named functions (P1 lands separately)."""
        defaults = dict(display_model=lambda model: "other", display_runner=lambda start: start.get("agent"))
        return mock.Mock(spec=list(names), **{k: v for k, v in {**defaults, **attrs}.items() if k in names})

    def consent(self):
        self.m.cmd_consent(mock.Mock(revoke=False, retention=90, yes=False))

    def revoke(self):
        self.m.cmd_consent(mock.Mock(revoke=True, yes=True))

    def test_scorecard_keeps_80_rows_in_reader_order_and_sums_unset_effort(self):
        calls = []
        rows = [dict(kind="implement", level=3, runner="claude", model="m%d" % i, effort="unset" if i in (0, 81) else "medium",
                     runs=i + 1, first_pass=.5, rework=.4, escalations=0, small=i < 4, extra="dropped") for i in range(82)]
        ledger = self.stub_ledger()
        def reader(since=None, project=None, model_key=None, runner_key=None):
            calls.append((since, project, model_key, runner_key))
            return rows
        ledger.scorecard_rows = reader
        block = self.m.scorecard_metrics(ledger, self.start)
        self.assertEqual(calls, [(self.start.isoformat(), None, ledger.display_model, ledger.display_runner)])
        self.assertEqual(len(block["rows"]), 80)
        self.assertEqual([r["model"] for r in block["rows"]][:2], ["m0", "m1"])
        self.assertEqual(block["truncated"], 2)
        self.assertEqual(block["effort_unset"], 1 + 82)
        self.assertNotIn("extra", block["rows"][0])
        self.assertEqual(set(block["rows"][0]), set(self.m.SCORECARD_KEYS))
        self.assertIsNone(self.m.scorecard_metrics(self.stub_ledger(scorecard_rows=lambda **k: []), self.start))
        self.assertIsNone(self.m.scorecard_metrics(mock.Mock(spec=["summary_rows"]), self.start))
        self.assertIsNone(self.m.scorecard_metrics(None, self.start))
        # An older ledger without either display mapping never exports raw models or installs.
        for lacking in ("display_model", "display_runner"):
            names = [n for n in ("scorecard_rows", "quota_rows", "display_model", "display_runner") if n != lacking]
            older = self.stub_ledger(names, scorecard_rows=mock.Mock(side_effect=AssertionError("not called")))
            self.assertIsNone(self.m.scorecard_metrics(older, self.start), lacking)

    def test_quota_spend_keeps_40_rows_takes_no_runner_key_and_is_null_without_judged_runs(self):
        row = dict(family="claude", pool="session/5h", model="claude-opus-5-5", effort="medium", pairs=6, median_pp=-1.5, small=False)
        block = dict(rows=[row] * 41, measured=6, unmeasured=dict(no_snapshot=20, stale=3, no_later_reading=9, window_reset=1,
                                                                   overlap=4, other=7), unreadable=2)
        calls = []
        def reader(**kwargs):
            calls.append(kwargs)
            return block
        ledger = self.stub_ledger(quota_rows=reader)
        spend = self.m.quota_spend_metrics(ledger, self.start)
        self.assertEqual(calls, [dict(since=self.start.isoformat(), model_key=ledger.display_model)])
        self.assertEqual(len(spend["rows"]), 40)
        self.assertEqual(spend["truncated"], 1)
        self.assertEqual(spend["unreadable"], 2)
        self.assertEqual(spend["rows"][0]["median_pp"], -1.5)
        self.assertEqual(spend["measured"], 6)
        self.assertEqual(spend["unmeasured"], dict(no_snapshot=20, stale=3, no_later_reading=9, window_reset=1, overlap=4))
        empty = dict(rows=[], measured=0, unmeasured=dict.fromkeys(self.m.QUOTA_REASONS, 0), unreadable=0)
        self.assertIsNone(self.m.quota_spend_metrics(self.stub_ledger(quota_rows=lambda **k: empty), self.start))
        unmeasured_only = dict(rows=[], measured=0, unmeasured=dict(no_snapshot=2), unreadable=0)
        only = self.m.quota_spend_metrics(self.stub_ledger(quota_rows=lambda **k: unmeasured_only), self.start)
        self.assertEqual((only["unmeasured"]["no_snapshot"], only["truncated"]), (2, 0))
        self.assertIsNone(self.m.quota_spend_metrics(mock.Mock(spec=["summary_rows"]), self.start))
        no_model = self.stub_ledger(("quota_rows", "display_runner"), quota_rows=mock.Mock(side_effect=AssertionError("not called")))
        self.assertIsNone(self.m.quota_spend_metrics(no_model, self.start))
        # The quota block does not depend on display_runner.
        no_runner = self.stub_ledger(("quota_rows", "display_model"), quota_rows=lambda **k: block)
        self.assertEqual(self.m.quota_spend_metrics(no_runner, self.start)["measured"], 6)

    def test_merge_gate_weeks_reasons_overrides_and_approve_to_merge(self):
        s = self.start
        events = [
            self.gate(s, 1, False, ["no-review", "checks"]), self.gate(s + timedelta(days=1), 1, True),
            self.gate(s + timedelta(days=8), 2, False, ["merge-state"]),
            self.gate(s + timedelta(days=8), 2, False, ["checks"], repo=Y),
            self.gate(self.today, 3, True, minute=5),
            # a reason outside the closed set is not counted
            self.gate(self.today, 4, False, ["unknown"], minute=6),
            # pr 1: passed before the merge (owner, neither override nor unchecked), approved 90 minutes before
            self.review(s + timedelta(days=1), 1, "APPROVE", hour=11), self.review(s + timedelta(days=1), 1, "REWORK", hour=11, minute=30),
            self.merge(s + timedelta(days=1), 1, "owner", hour=12, minute=30),
            # pr 2 in X: the latest earlier gate blocked: an override; approval 10 minutes before
            self.review(s + timedelta(days=8), 2, "APPROVE", hour=12, minute=20), self.merge(s + timedelta(days=8), 2, "owner"),
            # pr 3: auto after a pass; approval of another repository is not joined
            self.review(self.today, 3, "APPROVE", repo=Y, hour=11), self.merge(self.today, 3, "auto", hour=13),
            # pr 9: no gate at all: unchecked; an approval after the merge is not joined
            self.merge(self.today, 9, "owner", hour=10), self.review(self.today, 9, "APPROVE", hour=11),
        ]
        block = self.m.merge_gate_metrics(events, s)
        self.assertEqual(block["runs"], 6)
        self.assertEqual(block["passed"], 2)
        self.assertEqual(block["prs"], 5)
        self.assertEqual(len(block["weeks"]), 12)
        self.assertEqual(block["weeks"][0], dict(runs=2, passed=1))
        self.assertEqual(block["weeks"][1], dict(runs=2, passed=0))
        self.assertEqual(block["weeks"][11], dict(runs=2, passed=1))
        self.assertEqual(sum(w["runs"] for w in block["weeks"][2:11]), 0)
        self.assertEqual(list(block["reasons"]), list(self.m.BLOCK_REASONS))
        self.assertEqual(block["reasons"], {"no-review": 1, "rework-verdict": 0, "independence": 0, "fallback": 0, "router-marker": 0,
                                            "checks": 2, "write-access": 0, "merge-state": 1, "unknown": 1})
        self.assertEqual(block["merges"], dict(auto=1, owner=3, override=1, unchecked=1))
        self.assertEqual(block["approve_to_merge"], dict(n=2, p50_min=10, p90_min=90))
        self.assertIsNone(self.m.merge_gate_metrics([self.review(s, 1, "APPROVE")], s))
        only_merge = self.m.merge_gate_metrics([self.merge(s, 5, "owner")], s)
        self.assertEqual((only_merge["runs"], only_merge["merges"]["unchecked"], only_merge["approve_to_merge"]),
                         (0, 1, dict(n=0, p50_min=None, p90_min=None)))

    def test_merges_count_once_per_pull_request_and_joins_reach_before_the_period(self):
        s, before = self.start, self.start - timedelta(days=3)
        events = [
            # pr 1: blocked and approved before the period, merged inside it: an override with a 60-minute wait
            self.gate(before, 1, False, ["checks"]), self.review(before + timedelta(days=2), 1, "APPROVE", hour=23, minute=30),
            self.merge(s, 1, "owner", hour=0, minute=30),
            # pr 1 again: a retry of record, then merged: ignored by every number
            self.merge(s, 1, "auto", hour=1), self.merge(s + timedelta(days=1), 1, "owner"),
            # pr 2: merged before the period; its retry inside the period counts nowhere
            self.merge(before, 2, "auto"), self.merge(s + timedelta(days=2), 2, "owner"),
            # pr 3 in another repository: counted once, unchecked
            self.merge(self.today, 3, "auto", repo=Y), self.merge(self.today, 3, "auto", repo=Y, hour=14),
        ]
        block = self.m.merge_gate_metrics(events, s)
        self.assertEqual(block["merges"], dict(auto=1, owner=1, override=1, unchecked=1))
        self.assertEqual(block["approve_to_merge"], dict(n=1, p50_min=60, p90_min=60))
        # The gate run before the period joins but is not a run of the period.
        self.assertEqual((block["runs"], block["prs"], sum(w["runs"] for w in block["weeks"])), (0, 0, 0))
        self.assertEqual(block["reasons"]["checks"], 0)
        # Retained merge events only before the period still give a block, with zero counts.
        old = self.m.merge_gate_metrics([self.merge(before, 2, "auto")], s)
        self.assertEqual(old["merges"], dict(auto=0, owner=0, override=0, unchecked=0))

    def test_rounds_use_the_latest_measurement_per_repository_and_pull_request_in_the_period(self):
        s = self.start
        legacy = self.gate(s, 9, True)
        events = [
            dict(self.gate(s, 1, True, minute=20), rounds=2),
            dict(self.gate(s, 1, True), rounds=12),
            dict(self.gate(s, 1, True, repo=Y), rounds=0),
            dict(self.gate(s, 2, False, ["rework-verdict"]), rounds=7),
            dict(self.gate(s, 2, False, ["unknown"], minute=30), kinds=[], rounds=0),
            dict(self.gate(s - timedelta(days=1), 3, True), rounds=20),
            legacy,
        ]
        self.assertEqual(self.m.merge_gate_metrics(events, s)["rounds"], dict(n=3, p50=2, p90=7))
        self.assertEqual(self.m.merge_gate_metrics([legacy], s)["rounds"], dict(n=0, p50=None, p90=None))

    def test_first_recorded_review_and_latest_approval_have_different_waits(self):
        s = self.start
        events = [self.review(s, 31, "REWORK"), self.review(s, 31, "APPROVE", minute=15),
                  self.review(s, 31, "APPROVE", minute=25, repo=Y), self.merge(s, 31, "auto")]
        block = self.m.merge_gate_metrics(events, s)
        self.assertEqual(block["first_review_to_merge"], dict(n=1, p50_min=30, p90_min=30))
        self.assertEqual(block["approve_to_merge"], dict(n=1, p50_min=15, p90_min=15))

    def test_throughput_counts_merges_and_split_dispositions_once(self):
        s = self.start
        gate = dict(self.gate(s, 31, True, minute=5), splits={"code": 2, "security": 0}, rounds=3,
                    receipt_proof="merge-tree", budget_state="passed", budget_s=4, strict_base="strict", behind=False)
        events = [gate, gate, dict(gate, ts=self.ts(s, minute=8)), self.merge(s, 31, "owner"),
                  self.merge(s, 31, "auto", minute=40), self.merge(s, 31, "auto", repo=Y),
                  dict(self.job(s, "ran", "ok", wait=12, run=3, last="load"), pr=31),
                  self.job(s, "ran", "ok", wait=100, run=3, last="load")]
        block = self.m.throughput_metrics(events, {}, s, self.today)
        self.assertEqual(block["n"], 2)
        split = block["splits"]["code"]
        self.assertEqual((split["counts"]["n"], split["counts"]["p50"], split["rounds"]["p90"]), (1, 2, 3))
        self.assertEqual(block["splits"]["security"]["counts"], dict(n=1, p50=0, p90=0))
        obs = block["observations"]
        self.assertEqual(obs["heavy_wait"], dict(n=1, p50=12, p90=12))
        self.assertEqual(obs["heavy_outcome"], {"ran": 1})
        self.assertEqual(obs["receipt_proof"], {"merge-tree": 1})
        self.assertEqual(obs["budget_state"], {"passed": 1})
        self.assertEqual(obs["budget_time"]["p90"], 4)
        self.assertEqual(obs["strict_base"], {"strict": 1})
        self.assertEqual(obs["behind"], {"not behind": 1})

    def test_mixed_hosts_leave_partial_or_unattributed_review_rework_tokens_unknown(self):
        s = self.start
        events = []
        for pr in (1, 2, 3, 4):
            events.append(dict(self.merge(s, pr, "owner"), review_attempts=2))
            for attempt, host in enumerate(("claude", "codex"), 1):
                sid = f"{pr}-{host}"
                events.append(dict(ts=self.ts(s, hour=11), repo=X, event="session_start", sid=sid,
                                   host=host, source="startup", dispatch=None))
                row = dict(self.review(s, pr, "REWORK" if attempt == 1 else "APPROVE", minute=attempt),
                           sid=sid, review_attempt=attempt, review_tokens=100 * attempt)
                if pr == 2 and attempt == 2:
                    row.pop("review_tokens")
                if pr == 3 and attempt == 2:
                    row.pop("review_attempt")
                    row.pop("review_tokens")
                if pr == 4 and attempt == 2:
                    events.append(dict(row, review_tokens=300))  # contradictory reports of the same attempt
                events.extend((row, row))
        block = self.m.throughput_metrics(events, {}, s, self.today)
        self.assertEqual(block["tokens"], dict(n=1, p50=300, p90=300))
        self.assertEqual(block["n"], 4)

    def test_matched_cohorts_show_lower_slot_waits_without_claiming_token_savings(self):
        s = self.start
        starts, events = {}, []
        for day, pr, repo, wait, pick in ((s, 1, X, 60, True), (s, 2, X, 90, False),
                                          (self.today, 3, X, 10, True), (self.today, 4, Y, 8, True)):
            sid = f"s{pr}"
            dispatch = f"d{pr}"
            starts[dispatch] = dict(kind="review", pick_query=dict(level=2, **(
                dict(requested_level=2, selected_level=3, nearest_level=True) if pick else {})))
            events.extend([dict(ts=self.ts(day, hour=11), sid=sid, repo=repo, event="session_start", dispatch=dispatch),
                           dict(self.review(day, pr, "REWORK", repo=repo), sid=sid,
                                slot_wait_s=wait, slot_wait_cause="family-cap"),
                           dict(self.gate(day, pr, True, repo=repo, minute=10), rounds=1),
                           self.merge(day, pr, "auto", repo=repo)])
        block = self.m.throughput_metrics(events, starts, s, self.today)
        [row] = block["cohorts"]
        self.assertEqual((row["repo"], row["kinds"], row["level"]), (X, ["code", "security"], 2))
        self.assertEqual((row["before"]["n"], row["after"]["n"], block["unmatched"]), (2, 1, 1))
        self.assertEqual(row["before"]["slot_wait"], dict(n=2, p50=60, p90=90))
        self.assertEqual(row["after"]["slot_wait"], dict(n=1, p50=10, p90=10))
        self.assertEqual(row["after"]["rounds"], dict(n=1, p50=1, p90=1))
        self.assertEqual(row["before"]["tokens"], dict(n=0, p50=None, p90=None))
        self.assertEqual(row["after"]["tokens"], dict(n=0, p50=None, p90=None))
        self.assertEqual(block["route"], {"linked": 4, "pairs": [{"requested": 2, "selected": 3, "nearest": True, "n": 3}]})

    def test_heavy_jobs_fourteen_days_oldest_first(self):
        t = self.today
        events = [
            self.job(t - timedelta(days=14), "ran", "ok", wait=999, run=999, queue=50),  # outside the window
            self.job(t - timedelta(days=13), "ran", "ok", wait=10, run=100, queue=1),
            self.job(t - timedelta(days=13), "ran", "failed", wait=30, run=300, queue=None),
            self.job(t - timedelta(days=13), "gave-up-memory", "none", wait=1800, last="memory", queue=4),
            self.job(t, "ran", "stopped", wait=20, run=200, queue=0),
            self.job(t, "gave-up-timeout", "none", wait=1800, last="load"),
            self.job(t, "denied", "gate"),
        ]
        block = self.m.heavy_job_metrics(events, t)
        self.assertEqual(len(block["days"]), 14)
        self.assertEqual(block["days"][0], dict(date=(t - timedelta(days=13)).isoformat(), ran=2, gave_up=1, denied=0, peak_queue=4))
        self.assertEqual(block["days"][13], dict(date=t.isoformat(), ran=1, gave_up=1, denied=1, peak_queue=0))
        self.assertTrue(all(d["peak_queue"] is None and d["ran"] == 0 for d in block["days"][1:13]))
        self.assertEqual(block["outcomes"], {"ran": 3, "gave-up-memory": 1, "gave-up-timeout": 1, "denied": 1})
        self.assertEqual(block["results"], {"ok": 1, "failed": 1, "stopped": 1, "start-failed": 0})
        self.assertEqual(block["wait_s"], dict(n=3, p50=20, p90=30))
        self.assertEqual(block["run_s"], dict(n=3, p50=200, p90=300))
        self.assertEqual(block["peak_queue"], 4)
        self.assertIsNone(self.m.heavy_job_metrics(events[:1], t))
        quiet = self.m.heavy_job_metrics([self.job(t, "denied", "paused")], t)
        self.assertIsNone(quiet["peak_queue"])
        self.assertEqual(quiet["wait_s"], dict(n=0, p50=None, p90=None))

    def session_events(self):
        day = self.today
        start = dict(host="claude", dispatch=None, source="startup")
        now = datetime.now(timezone.utc)
        return [dict(ts=self.ts(day - timedelta(days=3)), sid="s1", repo=X, event="session_start", **start),
                dict(ts=self.ts(day - timedelta(days=3), minute=1), sid="s1", repo=X, event="router", depth="LITE", trigger="none"),
                dict(ts=self.ts(day - timedelta(days=3), minute=2), sid="s1", repo=X, event="first_edit"),
                dict(ts=(now - timedelta(minutes=5)).isoformat(), sid="s2", repo=X, event="session_start", **start)]

    def build(self, events):
        with mock.patch.object(self.m.fm, "read_events", return_value=(events, 0)):
            return self.m.build()

    def sessionless_extra(self):
        recent = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
        return [dict(self.gate(self.today, 1, True), ts=recent), dict(self.merge(self.today, 1, "auto"), ts=recent),
                dict(self.job(self.today, "ran", "ok", wait=5, run=60, queue=1), ts=recent),
                dict(self.gate(self.today, 2, False, ["checks"]), ts=recent),
                # the gate's denials carry the neutral repository code
                dict(self.job(self.today, "denied", "gate"), repo="00000000", ts=recent),
                dict(self.job(self.today - timedelta(days=40), "ran", "ok", wait=5, run=60))]

    def test_sessionless_events_leave_session_numbers_unchanged(self):
        self.consent()
        base, extra = self.session_events(), self.sessionless_extra()
        seen = []
        def collect(cwd, _, events=(), **kwargs):
            seen.append(list(events))
            return {"reason": "progress off"}
        with mock.patch.object(self.m.pp, "collect", side_effect=collect), \
                mock.patch.object(self.m.pp, "register_here", side_effect=AssertionError("no registration")):
            before, after = self.build(base), self.build(base + extra)
        for key in ("sessions", "kpi", "router", "activity", "use", "progress"):
            self.assertEqual(before[key], after[key], key)
        # The repositories pane and project registration see the same events, and never the neutral code.
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0], seen[1])
        self.assertFalse(any(e["event"] in self.m.SESSIONLESS or e["repo"] == "00000000" for e in seen[1]))
        self.assertEqual(before["freshness"]["latest_event"], after["freshness"]["latest_event"])
        self.assertEqual(before["running"]["live"], after["running"]["live"])
        self.assertEqual(after["running"]["live"]["claude"], 1)
        self.assertEqual(before["sources"][0], after["sources"][0])
        self.assertIsNone(before["merge_gate"])
        self.assertEqual(before["missing"]["merge_gate"], "no merge check recorded yet")
        self.assertEqual(before["missing"]["heavy_jobs"], "no heavy job recorded in 14 days")
        self.assertEqual((after["merge_gate"]["runs"], after["merge_gate"]["merges"]["auto"]), (2, 1))
        self.assertEqual(after["heavy_jobs"]["outcomes"], {"ran": 1, "gave-up-memory": 0, "gave-up-timeout": 0, "denied": 1})
        self.assertNotIn("merge_gate", after["missing"])
        self.assertNotIn("heavy_jobs", after["missing"])

    def test_null_blocks_name_their_reason_and_an_older_ledger_yields_null(self):
        data = self.build([])
        for key in ("scorecard", "quota_spend", "merge_gate", "heavy_jobs", "throughput"):
            self.assertIsNone(data[key])
            self.assertEqual(data["missing"][key], self.m.NO_CONSENT)
        self.consent()
        data = self.build([])
        # The ledger in this checkout predates the readers, or has no runs: no finished runs.
        self.assertEqual(data["missing"]["scorecard"], "no finished runs in this period")
        self.assertEqual(data["missing"]["quota_spend"], "no finished runs in this period")
        with mock.patch.object(self.m, "LEDGER", Path(self.tmp.name) / "absent.py"):
            data = self.build(self.session_events())
        self.assertEqual(data["missing"]["scorecard"], "the delegate skill is not installed")
        self.assertEqual(data["missing"]["merge_gate"], "no merge check recorded yet")

    def test_throughput_is_not_built_when_metrics_are_off_even_with_retained_events(self):
        self.consent()
        events = [self.merge(self.today, 31, "owner")]
        self.assertEqual(self.build(events)["throughput"]["n"], 1)
        env = {"FNL_METRICS": "off", "FNL_STATE_DIR": str(self.dir), "ORCHESTRATION_LEDGER": str(self.ledger)}
        with mock.patch.object(os, "environ", env), mock.patch.object(self.m, "throughput_metrics") as builder:
            block = self.build(events)
        builder.assert_not_called()
        self.assertIsNone(block["throughput"])
        self.assertEqual(block["missing"]["throughput"], self.m.METRICS_OFF)

    def wired_ledger(self, scorecard_rows, quota_rows):
        """The checkout's ledger with the P1 readers stubbed in, removed again when the test ends."""
        real = self.m.load_ledger()
        patch = mock.patch.multiple(real, create=True, scorecard_rows=scorecard_rows, quota_rows=quota_rows,
                                    display_model=lambda model: "other", display_runner=lambda start: start.get("agent"))
        patch.start()
        self.addCleanup(patch.stop)
        return real

    def test_build_wires_the_ledger_readers_and_a_failing_reader_leaves_only_its_view_empty(self):
        self.consent()
        row = dict(kind="review", level=2, runner="codex", model="gpt-6-astra", effort="none", runs=5, first_pass=1.0,
                   rework=0.0, escalations=0, small=False)
        def broken(**kwargs):
            raise ValueError("corrupt")
        real = self.wired_ledger(lambda **kwargs: [row], broken)
        with mock.patch.object(self.m, "load_ledger", return_value=real):
            data = self.build(self.session_events())
        self.assertEqual(data["scorecard"], dict(rows=[row], effort_unset=0, truncated=0))
        self.assertIsNone(data["quota_spend"])
        self.assertEqual(data["missing"]["quota_spend"], "no finished runs in this period")
        self.assertNotIn("scorecard", data["missing"])
        self.assertEqual(self.m.js_text(data).count("\n"), 1)

    def test_both_reader_blocks_publish_when_load_raises_on_a_malformed_line(self):
        self.consent()
        row = dict(kind="review", level=2, runner="codex", model="gpt-6-astra", effort="none", runs=5, first_pass=1.0,
                   rework=0.0, escalations=0, small=False)
        spend = dict(rows=[], measured=0, unmeasured=dict(no_snapshot=1), unreadable=1)
        real = self.wired_ledger(lambda **kwargs: [row], lambda **kwargs: spend)
        unhashable = TypeError("unhashable type: 'list'")
        with mock.patch.object(self.m, "load_ledger", return_value=real), \
                mock.patch.object(real, "load", side_effect=unhashable), \
                mock.patch.object(real, "summary_rows", side_effect=unhashable):
            data = self.build(self.session_events())
        self.assertEqual(data["scorecard"], dict(rows=[row], effort_unset=0, truncated=0))
        self.assertEqual(data["quota_spend"]["unreadable"], 1)
        self.assertNotIn("scorecard", data["missing"])
        self.assertNotIn("quota_spend", data["missing"])

    def test_runners_reach_the_page_only_as_agent_words(self):
        self.consent()
        start = dict(kind="implement", level=3, agent="claude", install="claudeacmeproject", model="acme-roadmap", effort="high")
        def scorecard_rows(since=None, model_key=None, runner_key=None):
            return [dict(kind=start["kind"], level=3, runner=runner_key(start), model=model_key(start["model"]), effort="high",
                         runs=5, first_pass=.8, rework=.2, escalations=0, small=False)]
        real = self.wired_ledger(scorecard_rows, lambda **kwargs: dict(rows=[], measured=0, unmeasured={}, unreadable=0))
        with mock.patch.object(self.m, "load_ledger", return_value=real):
            text = self.m.js_text(self.build(self.session_events()))
        self.assertIn('"runner":"claude"', text)
        self.assertNotIn("acme", text)

    def run_args(self):
        return mock.Mock(open=False, throttle=None, cwd=None, register_here=False)

    def publish_with_events(self, events):
        """A fresh publish through cmd_run over a store retaining the events; returns data.js and the store's bytes."""
        self.dir.mkdir(parents=True, exist_ok=True)
        store = self.dir / ("events-%s.jsonl" % self.today.strftime("%Y-%m"))
        store.write_text("".join(json.dumps(e) + "\n" for e in events))
        before = store.read_bytes()
        with mock.patch.object(self.m.fm, "read_events", return_value=(events, 0)), \
                mock.patch.object(self.m.pp, "collect", return_value={"reason": "progress off"}):
            self.m.cmd_run(self.run_args())
        self.assertEqual(store.read_bytes(), before, "the publish leaves the retained events unchanged")
        return (self.dir / "data.js").read_text()

    def assert_no_block_data(self, text, reason):
        data = json.loads(text[len("window.FNL_DATA = "):-2])
        for key in ("scorecard", "quota_spend", "merge_gate", "heavy_jobs"):
            self.assertIsNone(data[key], key)
            self.assertEqual(data["missing"][key], reason, key)
        for key in ('"reasons"', '"merges"', '"outcomes"', '"peak_queue"', '"effort_unset"', '"median_pp"'):
            self.assertNotIn(key, text)

    def guarded_builders(self):
        never = AssertionError("not called without consent")
        real = self.wired_ledger(mock.Mock(side_effect=never), mock.Mock(side_effect=never))
        return [mock.patch.object(self.m, "load_ledger", return_value=real),
                mock.patch.object(self.m, "merge_gate_metrics", side_effect=never),
                mock.patch.object(self.m, "heavy_job_metrics", side_effect=never),
                mock.patch.object(self.m, "scorecard_metrics", side_effect=never),
                mock.patch.object(self.m, "quota_spend_metrics", side_effect=never)]

    def test_no_block_is_published_after_revoke_or_with_metrics_off(self):
        events = self.session_events() + self.sessionless_extra()
        self.consent()
        self.revoke()
        patches = self.guarded_builders()
        for p in patches:
            p.start()
        try:
            # Revoke first, then a fresh refresh: none of the four blocks, events left on disk.
            self.assert_no_block_data(self.publish_with_events(events), self.m.NO_CONSENT)
            self.consent()
            for value in ("off", "OFF", "Off"):
                with mock.patch.dict(os.environ, {"FNL_METRICS": value}):
                    self.assert_no_block_data(self.publish_with_events(events), self.m.METRICS_OFF)
        finally:
            for p in patches:
                p.stop()
        text = self.publish_with_events(events)
        data = json.loads(text[len("window.FNL_DATA = "):-2])
        self.assertEqual(data["merge_gate"]["runs"], 2)
        self.assertEqual(data["heavy_jobs"]["outcomes"]["denied"], 1)

    def test_the_four_blocks_round_trip_through_js_text_escaped(self):
        hostile = "</script><b>& "
        data = {"scorecard": {"rows": [dict(kind="implement", level=1, runner="claude", model=hostile, effort="low", runs=1,
                                            first_pass=1.0, rework=0.0, escalations=0, small=True)], "effort_unset": 0, "truncated": 0},
                "quota_spend": {"rows": [], "measured": 0, "unmeasured": {"no_snapshot": 1}, "unreadable": 0, "truncated": 0},
                "merge_gate": {"runs": 0, "passed": 0, "prs": 0, "weeks": [], "reasons": {hostile: 1},
                               "approve_to_merge": {"n": 0, "p50_min": None, "p90_min": None}, "merges": {}},
                "heavy_jobs": {"days": [{"date": hostile}], "outcomes": {}, "results": {}, "wait_s": {}, "run_s": {}, "peak_queue": None}}
        text = self.m.js_text(data)
        self.assertNotIn("</script>", text)
        self.assertNotIn("<", text)
        self.assertNotIn("&", text)
        self.assertEqual(json.loads(text[len("window.FNL_DATA = "):-2]), data)


class RefreshOverlapTest(unittest.TestCase):
    """Overlapping rebuilds. Threads stand in for hook processes; the lock is the operating system's, so they exclude each other."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        account(self, Path(self.tmp.name) / "home")
        patcher = mock.patch.dict(os.environ, {"FNL_STATE_DIR": str(Path(self.tmp.name) / "state")})
        patcher.start()
        self.addCleanup(patcher.stop)
        spec = importlib.util.spec_from_file_location("fnl_refresh_overlap", REFRESH)
        self.refresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.refresh)
        self.state = Path(self.tmp.name) / "state"

    @staticmethod
    def data(tag="x"):
        return {"tag": tag, "missing": {}, "period": {"from": "", "to": ""}, "sessions": {"total": 0, "unclassified": 0}, "errors": 0}

    @staticmethod
    def args(throttle=None, open_page=False):
        return mock.Mock(throttle=throttle, open=open_page, cwd=None)

    def test_a_run_waits_for_a_rebuild_in_progress_and_then_rebuilds_so_the_newest_data_wins(self):
        inside, release, order = threading.Event(), threading.Event(), []

        def build():
            order.append("build")
            if len(order) == 1:
                inside.set()
                release.wait(5)
            return self.data("first" if len(order) == 1 else "second")

        with mock.patch.object(self.refresh, "build", build):
            first = threading.Thread(target=self.refresh.cmd_run, args=(self.args(),))
            first.start()
            self.assertTrue(inside.wait(5))
            second = threading.Thread(target=self.refresh.cmd_run, args=(self.args(),))
            second.start()
            time.sleep(0.3)
            self.assertEqual(order, ["build"], "the second run waits while the first builds")
            release.set()
            first.join(5)
            second.join(5)
        self.assertEqual(len(order), 2)
        self.assertIn('"tag":"second"', (self.state / "data.js").read_text())

    def test_a_throttled_run_that_waited_skips_because_the_data_it_waited_for_is_fresh(self):
        inside, release, builds = threading.Event(), threading.Event(), []

        def build():
            builds.append(1)
            inside.set()
            release.wait(5)
            return self.data()

        with mock.patch.object(self.refresh, "build", build):
            first = threading.Thread(target=self.refresh.cmd_run, args=(self.args(),))
            first.start()
            self.assertTrue(inside.wait(5))
            second = threading.Thread(target=self.refresh.cmd_run, args=(self.args(throttle=10),))
            second.start()
            time.sleep(0.2)
            release.set()
            first.join(5)
            second.join(5)
        self.assertEqual(len(builds), 1)

    def test_a_forced_run_after_a_throttled_one_still_rebuilds(self):
        with mock.patch.object(self.refresh, "build", return_value=self.data()) as build:
            self.refresh.cmd_run(self.args(throttle=10))
            self.refresh.cmd_run(self.args())
        self.assertEqual(build.call_count, 2)

    def test_a_run_gives_up_after_the_wait_and_never_hangs(self):
        self.state.mkdir(parents=True)
        held = self.refresh.take_lock(self.state / "refresh.lock", 0)
        try:
            started = time.monotonic()
            with mock.patch.object(self.refresh, "LOCK_WAIT", 0.2), mock.patch.object(self.refresh, "build") as build:
                self.refresh.cmd_run(self.args())
            self.assertLess(time.monotonic() - started, 3)
        finally:
            os.close(held)
        build.assert_not_called()

    def test_a_lock_file_left_by_a_killed_process_does_not_block(self):
        self.state.mkdir(parents=True)
        (self.state / "refresh.lock").write_text("")
        with mock.patch.object(self.refresh, "build", return_value=self.data()) as build:
            self.refresh.cmd_run(self.args())
        self.assertEqual(build.call_count, 1)

    def test_two_processes_cannot_hold_the_lock_at_once(self):
        self.state.mkdir(parents=True)
        first = self.refresh.take_lock(self.state / "refresh.lock", 0)
        self.assertIsNotNone(first)
        try:
            self.assertIsNone(self.refresh.take_lock(self.state / "refresh.lock", 0))
        finally:
            os.close(first)
        second = self.refresh.take_lock(self.state / "refresh.lock", 0)
        self.assertIsNotNone(second, "released when the holder closes it")
        os.close(second)

    def test_a_symlink_directory_or_fifo_at_the_lock_name_is_refused_without_blocking(self):
        self.state.mkdir(parents=True)
        lock = self.state / "refresh.lock"
        target = Path(self.tmp.name) / "elsewhere"
        lock.symlink_to(target)
        self.assertIsNone(self.refresh.take_lock(lock, 0))
        self.assertFalse(target.exists())
        lock.unlink()
        lock.mkdir()
        self.assertIsNone(self.refresh.take_lock(lock, 0))
        lock.rmdir()
        os.mkfifo(lock)
        started = time.monotonic()
        self.assertIsNone(self.refresh.take_lock(lock, 0))
        self.assertLess(time.monotonic() - started, 2)

    def test_a_refused_lock_does_not_lose_the_request_to_open_the_page(self):
        self.state.mkdir(parents=True)
        (self.state / "dashboard.html").write_text("<html></html>")
        held = self.refresh.take_lock(self.state / "refresh.lock", 0)
        try:
            with mock.patch.object(self.refresh, "LOCK_WAIT", 0.1), mock.patch.object(self.refresh.webbrowser, "open") as opened, \
                    mock.patch.object(self.refresh, "build") as build:
                self.refresh.cmd_run(self.args(open_page=True))
        finally:
            os.close(held)
        opened.assert_called_once()
        build.assert_not_called()

    def test_purge_leaves_the_lock_file_so_a_holder_keeps_the_only_lock(self):
        self.state.mkdir(parents=True)
        held = self.refresh.take_lock(self.state / "refresh.lock", 0)
        try:
            self.refresh.cmd_purge(mock.Mock(yes=True))
            self.assertTrue((self.state / "refresh.lock").exists())
            self.assertIsNone(self.refresh.take_lock(self.state / "refresh.lock", 0))
        finally:
            os.close(held)


class PurgeStoresTest(unittest.TestCase):
    """cmd_purge in process, with a temporary account home and an override state folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = account(self, Path(self.tmp.name) / "home")
        spec = importlib.util.spec_from_file_location("fnl_refresh_purge", REFRESH)
        self.refresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.refresh)
        self.fm = self.refresh.fm
        patcher = mock.patch.dict(os.environ, {})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("FNL_STATE_DIR", None)
        os.environ.pop("FNL_METRICS", None)
        self.fm.write_consent(90)
        self.canonical = self.home / ".finolabs/vibecode/state"
        (self.canonical / "markers").mkdir(mode=0o700)
        for name in ("events-2026-01.jsonl", "data.js", "markers/sess-1"):
            (self.canonical / name).write_text("{}\n")
        (self.canonical / "projects.json").write_text("{}")
        self.override = Path(self.tmp.name) / "override"
        self.override.mkdir(mode=0o700)
        os.environ["FNL_STATE_DIR"] = str(self.override)

    def purge(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.refresh.cmd_purge(mock.Mock(yes=True))
        return out.getvalue().splitlines()

    def test_a_ticket_folder_that_raises_counts_as_incomplete(self):
        with mock.patch.object(self.fm, "purge_tickets", side_effect=OSError):
            lines = self.purge()
        self.assertEqual(lines[1:], [RefreshTest.TICKET_LINE])
        self.assertEqual(sorted(p.name for p in self.canonical.iterdir()), ["consent.json", "markers"])

    def test_an_unreadable_override_still_purges_the_default_state_folder(self):
        with mock.patch.object(self.fm, "_open_store", side_effect=PermissionError):
            lines = self.purge()
        self.assertEqual(lines, ["purge: removed 4 files", RefreshTest.STATE_LINE])
        self.assertEqual(sorted(p.name for p in self.canonical.iterdir()), ["consent.json", "markers"])
        self.assertEqual(list((self.canonical / "markers").iterdir()), [])

    def test_prune_under_the_override_trims_the_default_folder_before_the_error(self):
        with mock.patch.object(self.fm, "_open_store", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.fm.prune(30, at=datetime(2026, 12, 15, tzinfo=timezone.utc))
        self.assertFalse((self.canonical / "events-2026-01.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
