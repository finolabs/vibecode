"""Lightweight CI: the merge-tree budget preflight and its receipt (review-merge-throughput parts C3 and D).

Every repository, home and cache lives in the per-run scratch of `tests/scratch_fixture.py`; heavy_run.py is replaced
by a stand-in that records the working folder and runs the command, so no machine-wide lock is taken.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account
from tests.merge_check_fixture import WRITERS, comment, marker, mc
from tests.scratch_fixture import scratch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/verify/scripts'

FAKE_HEAVY = """import json, os, subprocess, sys
args = sys.argv[1:]
with open(%r, 'a') as log:
    log.write(json.dumps({'cwd': os.getcwd(), 'label': args[args.index('--label') + 1]}) + '\\n')
sys.exit(subprocess.call(args[args.index('--') + 1:]))
"""

# The synthetic budget: the bytes of every .txt file in the candidate must stay within the ceiling.
BUDGET = """import pathlib, sys
total = sum(len(path.read_bytes()) for path in pathlib.Path('.').rglob('*.txt'))
print('budget: %d of %d' % (total, int(sys.argv[1])))
sys.exit(1 if total > int(sys.argv[1]) else 0)
"""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MergeTreeTest(unittest.TestCase):
    def setUp(self):
        self.scratch = scratch(self)
        self.home = account(self, self.scratch.home)
        environment = mock.patch.dict(os.environ, self.scratch.env(), clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        # tempfile caches the first TMPDIR it reads; reset it so each test's scratch TMPDIR is used, not a removed one
        cached = mock.patch.object(tempfile, 'tempdir', None)
        cached.start()
        self.addCleanup(cached.stop)
        self.log = self.scratch.path / 'heavy.log'
        self.fake = self.scratch.path / 'fake_heavy_run.py'
        self.fake.write_text(FAKE_HEAVY % str(self.log))
        self.budget = self.scratch.path / 'budget.py'  # the trusted command lives outside every candidate
        self.budget.write_text(BUDGET)
        self.repo = self.scratch.repo('repo')
        self.git('remote', 'add', 'origin', 'https://github.com/acme/demo.git')
        self.base = self.commit('base.txt', 'x' * 20, 'Add the base file')
        self.head_a = self.branch('a', 'a.txt', 'a' * 50)
        self.head_b = self.branch('b', 'b.txt', 'b' * 50)
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        self.checks = load('checks_for_lightweight_ci', SCRIPTS / 'checks.py')
        self.checks.HEAVY = self.fake
        self.cl = self.checks.cl
        self.code = self.checks.pp.repository_code(self.repo)
        self.store(ceiling=100)

    def git(self, *args):
        return self.scratch.git(self.repo, *args)

    def commit(self, name, text, message):
        (self.repo / name).write_text(text)
        self.git('add', name)
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def branch(self, name, path, text):
        """A green head on its own branch from the base; the checkout goes back to main."""
        self.git('switch', '-q', '-c', name, self.base)
        head = self.commit(path, text, 'Add ' + path)
        self.git('switch', '-q', 'main')
        return head

    def land(self, name):
        """The plugin merged branch `name`: the base advances to the merge commit."""
        self.git('merge', '-q', '--no-ff', '-m', 'Land ' + name, name)
        return self.git('rev-parse', 'HEAD')

    def store(self, ceiling, receipt=False, marked=True):
        """The approved project file, as checks_setup.py writes it; the budget check is marked for the merge-tree."""
        checks = [['budget', [sys.executable, str(self.budget), str(ceiling)]]]
        raw = self.cl.render_project(checks, receipt, frozenset(), frozenset({'budget'} if marked else ()))
        folder = self.repo / '.finolabs/vibecode'
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.repo / '.finolabs', 0o700)
        os.chmod(folder, 0o700)
        (folder / 'checks.json').write_bytes(raw)
        os.chmod(folder / 'checks.json', 0o600)
        self.cl.write_approved(self.code, hashlib.sha256(raw).hexdigest(),
                               self.cl.store.identity_digest(self.cl.layout(self.repo)[0]))
        (self.repo / '.git/info/exclude').write_text('.finolabs/\n')
        return checks

    def preflight(self, base, head):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.checks.main(['merge-tree', '--base', base, '--head', head])
        return code, out.getvalue()

    def gate(self, base, head):
        return mc.merge_tree_receipt(base, head, 'acme/demo')

    def evaluate(self, base, head, hosted=()):
        comments = [comment(marker(kind, 'APPROVE', head=head) + '\nReviewer: codex model=synthetic\nreport')
                    for kind in ('code', 'security')]
        data = {'state': 'OPEN', 'headRefOid': head, 'baseRefOid': base, 'author': {'login': 'owner'},
                'comments': comments, 'reviews': [], 'statusCheckRollup': list(hosted), 'mergeStateStatus': 'CLEAN',
                'body': ''}
        return mc.evaluate(data, lambda who: who in WRITERS, adopted=False, local_receipt=mc.local_receipt,
                           repo='acme/demo', merge_tree=mc.merge_tree_receipt)

    def launches(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def merge_line(self, lines):
        return next(line for line in lines if 'checks: merge-tree:' in line)

    def test_two_green_heads_that_overflow_together_are_caught_once_the_first_lands(self):
        """D acceptance: each head is green alone; after the first lands, the second's receipt is stale and checking
        the current candidate catches the overflow before a merge."""
        for head in (self.head_a, self.head_b):
            code, out = self.preflight(self.base, head)
            self.assertEqual(code, 0, out)
            self.assertTrue(self.gate(self.base, head)[0], out)
        merged = self.land('a')
        matched, reason = self.gate(merged, self.head_b)
        self.assertFalse(matched)
        self.assertIn('stale', reason)
        code, out = self.preflight(merged, self.head_b)
        self.assertEqual(code, 1, out)
        self.assertIn('check budget failed on the merged tree', out)  # 20 + 50 + 50 bytes exceed the ceiling of 100
        matched, reason = self.gate(merged, self.head_b)
        self.assertEqual((matched, reason.split(' on ')[0]), (False, 'check budget failed'))
        ok, lines = self.evaluate(merged, self.head_b, hosted=[{'name': 'validate', 'conclusion': 'SUCCESS'}])
        self.assertFalse(ok, lines)
        self.assertTrue(self.merge_line(lines).startswith('BLOCK checks: merge-tree: check budget failed'), lines)
        # A rerun with the same approved policy keeps the same ceiling and the same answer.
        self.assertEqual(self.preflight(merged, self.head_b)[0], 1)

    def test_the_candidate_is_materialized_outside_the_caller_checkout_which_stays_untouched(self):
        before = (self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain', '--untracked-files=all'),
                  (self.repo / '.git/index').read_bytes())
        self.assertEqual(self.preflight(self.base, self.head_b)[0], 0)
        after = (self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain', '--untracked-files=all'),
                 (self.repo / '.git/index').read_bytes())
        self.assertEqual(before, after)
        [launch] = self.launches()
        self.assertEqual(launch['label'], 'check budget')
        self.assertFalse(Path(launch['cwd']).resolve().is_relative_to(self.repo.resolve()), launch)
        self.assertFalse(Path(launch['cwd']).exists())  # the scratch is removed after the run

    def test_a_green_exact_pair_passes_without_hosted_ci(self):
        self.store(ceiling=100, receipt=True)
        self.cl.write_receipt(self.code, self.head_b, self.cl.list_digest(
            [['budget', [sys.executable, str(self.budget), '100']]]))
        self.assertEqual(self.preflight(self.base, self.head_b)[0], 0)
        ok, lines = self.evaluate(self.base, self.head_b)
        self.assertTrue(ok, lines)
        self.assertIn(f'ok    checks: local receipt ({self.head_b[:12]})', lines)
        self.assertTrue(self.merge_line(lines).startswith('ok    checks: merge-tree: budget passed'), lines)

    def test_a_head_receipt_never_stands_in_for_the_merge_tree_receipt(self):
        self.store(ceiling=100, receipt=True)
        self.cl.write_receipt(self.code, self.head_b, self.cl.list_digest(
            [['budget', [sys.executable, str(self.budget), '100']]]))
        ok, lines = self.evaluate(self.base, self.head_b)
        self.assertFalse(ok, lines)
        self.assertIn(f'ok    checks: local receipt ({self.head_b[:12]})', lines)
        self.assertEqual(self.merge_line(lines),
                         f'BLOCK checks: merge-tree: no merge-tree receipt for head {self.head_b[:12]}')

    def test_a_moved_head_or_a_changed_policy_invalidates_the_receipt(self):
        self.assertEqual(self.preflight(self.base, self.head_b)[0], 0)
        self.git('switch', '-q', 'b')
        moved = self.commit('notes.md', 'notes\n', 'Add notes')
        self.git('switch', '-q', 'main')
        self.assertEqual(self.gate(self.base, moved), (False, f'no merge-tree receipt for head {moved[:12]}'))
        self.store(ceiling=200)
        self.assertEqual(self.gate(self.base, self.head_b), (False, 'merge-tree receipt is for another check policy'))

    def test_a_conflict_or_an_unavailable_object_runs_nothing_and_blocks_naming_the_cause(self):
        self.git('switch', '-q', '-c', 'c', self.base)
        conflicting = self.commit('base.txt', 'c' * 20, 'Change the base file on a branch')
        self.git('switch', '-q', 'main')
        advanced = self.commit('base.txt', 'm' * 20, 'Change the base file on main')
        code, out = self.preflight(advanced, conflicting)
        self.assertEqual(code, 1, out)
        self.assertIn('conflict', out)
        matched, reason = self.gate(advanced, conflicting)
        self.assertFalse(matched)
        self.assertIn('conflict', reason)
        missing = '0' * 40
        code, out = self.preflight(missing, self.head_b)
        self.assertEqual(code, 1, out)
        self.assertIn(f'base {missing[:12]} is not available in this clone', out)
        self.assertEqual(self.gate(missing, self.head_b), (False, f'base {missing[:12]} is not available in this clone'))
        self.assertEqual(self.launches(), [])

    def test_a_check_that_did_not_run_writes_no_receipt_and_drops_the_old_one(self):
        self.assertEqual(self.preflight(self.base, self.head_b)[0], 0)
        self.checks.run_one = lambda name, argv, root, *, report=None: 75  # heavy_run's wait cap: no test ran
        code, out = self.preflight(self.base, self.head_b)
        self.assertEqual(code, 1)
        self.assertIn('no test ran', out)
        self.assertEqual(self.gate(self.base, self.head_b), (False, f'no merge-tree receipt for head {self.head_b[:12]}'))

    def test_a_base_advance_after_the_preflight_is_the_reported_residual_race(self):
        """The gate answered for the pair it saw; a base that advances afterwards (or a merge outside the plugin) is not
        covered until the gate runs again, which then refuses."""
        self.assertEqual(self.preflight(self.base, self.head_b)[0], 0)
        earlier = self.gate(self.base, self.head_b)
        self.assertTrue(earlier[0])
        merged = self.land('a')
        self.git('merge', '-q', '--no-ff', '-m', 'Land b outside the plugin', 'b')
        total = sum(len(path.read_bytes()) for path in self.repo.glob('*.txt'))
        self.assertGreater(total, 100)  # the overflow landed although the earlier answer was a pass
        self.assertFalse(self.gate(merged, self.head_b)[0])

    def test_without_a_marked_check_the_gate_is_off(self):
        self.store(ceiling=100, marked=False)
        self.assertIsNone(self.gate(self.base, self.head_b))
        ok, lines = self.evaluate(self.base, self.head_b, hosted=[{'name': 'validate', 'conclusion': 'SUCCESS'}])
        self.assertTrue(ok, lines)
        self.assertFalse(any('merge-tree' in line for line in lines))
        code, out = self.preflight(self.base, self.head_b)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.launches(), [])

    def test_a_merge_check_run_as_the_hosted_status_reads_no_local_proof_and_no_ci_log(self):
        """--ci-context consults neither receipt; hosted evidence is the check metadata of the pull request read only."""
        self.assertEqual(self.preflight(self.base, self.head_b)[0], 0)
        data = {'state': 'OPEN', 'headRefOid': self.head_b, 'baseRefOid': self.base, 'author': {'login': 'owner'},
                'comments': [], 'reviews': [], 'statusCheckRollup': [{'name': 'validate', 'conclusion': 'SUCCESS'}],
                'mergeStateStatus': 'CLEAN', 'body': ''}
        calls, seen = [], []

        def gh(*args):
            calls.append(args)
            return json.dumps(data)
        out = io.StringIO()
        with mock.patch.object(mc, 'gh', gh), \
                mock.patch.object(mc, 'adoption_at', return_value=(False, False)), \
                mock.patch.object(mc, 'permission', return_value=True), \
                mock.patch.object(mc, 'compare', return_value=([{'filename': 'x.py', 'status': 'modified'}], self.base)), \
                mock.patch.object(mc, 'required_kinds', return_value=({'code', 'security'}, [])), \
                mock.patch.object(mc, 'merge_tree_receipt', lambda *args: seen.append(args)), \
                mock.patch.object(mc, 'local_receipt', lambda *args: seen.append(args)), \
                mock.patch('sys.stdout', out):
            code = mc.main(['7', '--repo', 'acme/demo', '--ci-context', 'merge-check'])
        self.assertEqual(code, 1, out.getvalue())  # no review yet; the checks line itself is hosted metadata
        self.assertIn('ok    checks: all passed', out.getvalue())
        self.assertEqual(seen, [])
        self.assertEqual([call[:2] for call in calls], [('pr', 'view')])

if __name__ == '__main__':
    unittest.main()
