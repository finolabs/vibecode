"""Repository coverage, registry and interview answers, using synthetic account state."""

import json
import os
import time
from unittest.mock import patch

from tests.test_afk import AfkBase, ORIGIN_CONFIG, ROWS


class AfkRepositoriesTest(AfkBase):
    def setUp(self):
        super().setUp()
        self.setup_config()
        self.other = self.home / 'other'
        (self.other / '.git').mkdir(parents=True)
        (self.other / '.git/HEAD').write_text('ref: refs/heads/topic\n')
        (self.other / '.git/config').write_text(ORIGIN_CONFIG.replace('/demo.git', '/other.git'))
        self.registry = self.root / 'repositories.json'

    def ok(self, *args):
        status, output = self.invoke(*args)
        self.assertEqual(status, 0, output)
        return output

    def refused(self, *args):
        status, output = self.invoke(*args)
        self.assertEqual(status, 3, output)
        return output

    def items(self, value):
        path = self.cwd / '.finolabs/briefs/items.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return str(path)

    def test_registry_is_private_and_does_not_select_coverage(self):
        self.ok('repos', 'add', '--repo', str(self.other))
        self.assertEqual(self.registry.stat().st_mode & 0o777, 0o600)
        self.assertIn('Covered by this lease: yes', self.ok('start'))
        self.assertEqual(len(self.lease()['repositories']), 1)
        self.cwd = self.other
        self.assertIn('Covered by this lease: no', self.ok('effective'))
        self.check(paths=['README.md'], tier=3, code='not-covered')
        self.check(argv=['printenv'], tier=3, code='floor')
        self.refused('goal', '--items-file', self.items([]))
        self.refused('log', '--kind', 'parked')
        self.refused('repos', 'remove')
        self.refused('repos', 'add')
        self.refused('repos', 'coordinator', '--clear')

    def test_only_explicit_repositories_enter_the_lease(self):
        self.cwd = self.home
        self.refused('start')
        self.refused('start', '--repo', str(self.repo), '--repo', str(self.home / 'missing'))
        self.assertFalse((self.state / 'lease.json').exists())
        self.assertIn('Covered by this lease: no', self.ok('start', '--repo', str(self.repo)))
        self.check(paths=['README.md'], tier=3, code='not-covered')
        unknown = self.home / 'unknown'
        unknown.mkdir()
        (unknown / '.git').symlink_to(self.repo / '.git')
        self.cwd = unknown
        self.check(paths=['README.md'], tier=3, code='not-covered')

    def test_missing_and_invalid_coverage_read_as_no_lease(self):
        for coverage in (None, [], 'a' * 64, ['a' * 64] * 2, ['A' * 64], [3],
                         [f'{n:064x}' for n in range(33)]):
            with self.subTest(coverage=coverage):
                self.ok('start')
                previous = self.lease()['id']
                self.change_lease(lambda lease: lease.pop('repositories') if coverage is None else
                                  lease.update(repositories=coverage))
                self.check(paths=['README.md'], tier=3, code='no-lease')
                self.ok('start')
                self.assertNotEqual(self.lease()['id'], previous)
                self.ok('stop', '--all')

    def test_worktree_and_main_checkout_share_one_coverage_and_registry_entry(self):
        worktree = self.home / 'topic'
        worktree.mkdir()
        metadata = self.repo / '.git/worktrees/topic'
        metadata.mkdir(parents=True)
        (metadata / 'gitdir').write_text(str(worktree / '.git') + '\n')
        (metadata / 'commondir').write_text('../..\n')
        (worktree / '.git').write_text(f'gitdir: {metadata}\n')
        self.ok('repos', 'add', '--repo', str(worktree))
        rows = json.loads(self.ok('repos', 'list', '--json'))
        self.assertEqual(rows[0]['checkout'], str(self.repo))
        self.ok('start', '--repo', str(self.repo), '--repo', str(worktree))
        self.assertEqual(self.lease()['repositories'], [rows[0]['identity']])
        self.cwd = worktree
        self.check(paths=['README.md'])

    def test_mutation_and_push_must_name_the_checkout_target_even_when_guards_are_open(self):
        self.setup_config('## afk\n- Default branch: open\n')
        self.ok('start', '--repo', str(self.repo), '--repo', str(self.other))
        for argv in (
            ['gh', 'pr', 'merge', '1', '--repo', 'example/other'],
            ['gh', 'pr', 'comment', 'https://github.com/example/other/pull/1', '--body', 'hello'],
            ['gh', 'issue', 'transfer', '1', 'example/other'],
            ['gh', 'api', '-X', 'POST', 'repos/example/other/issues'],
            ['gh', 'variable', 'list', '-oRexample/demo'],
            ['git', 'push', 'https://github.com/example/other.git', 'topic'],
            ['git', '-C', str(self.other), 'push', 'origin', 'topic'],
        ):
            with self.subTest(argv=argv):
                self.check(argv=argv, tier=3, code='not-covered')
        self.check(argv=['gh', 'pr', 'merge', '1', '--repo', 'example/demo'])
        self.check(argv=['git', 'push', 'origin', 'topic'])

    def test_joined_github_repo_options_use_the_checkout_target(self):
        self.ok('start')
        for repo, tier, code in (('example/other', 3, 'not-covered'), ('example/demo', 1, 'allowed')):
            for options in (['-dR', repo], ['-dR' + repo], ['-dR=' + repo]):
                with self.subTest(options=options):
                    self.check(argv=['gh', 'pr', 'merge', '5', *options], tier=tier, code=code)

    def test_api_writes_require_a_repository_in_the_endpoint(self):
        self.ok('start')
        for args in (
            ['-X', 'PATCH', 'repositories/123'],
            ['-iXDELETE', '/repositories/123'],
            ['--method=POST', 'user/repos'],
            ['user/repos', '-ifname=demo'],
            ['user/repos', '--input', 'payload.json'],
            ['-H', 'repos/example/demo', 'user/repos', '--raw-field=name=demo'],
        ):
            with self.subTest(args=args):
                self.check(argv=['gh', 'api', *args], tier=3, code='not-covered')
        self.check(argv=['env', 'GH_REPO=example/demo', 'gh', 'api', '-XPOST', 'user/repos'],
                   tier=3, code='not-covered')
        for args in (
            ['repositories/123'],
            ['-iXGET', 'user/repos', '-fname=demo'],
            ['user/repos', '-H', 'Accept: application/json'],
            ['repos/example/demo/issues', '-fname=demo'],
            ['repos/{owner}/{repo}/issues', '-XPOST'],
        ):
            with self.subTest(args=args):
                self.check(argv=['gh', 'api', *args])

    def test_answers_are_replaced_screened_scoped_and_cleared(self):
        self.ok('start', '--repo', str(self.repo), '--repo', str(self.other))
        original = [{'question': 'Which task?', 'answer': 'Keep the first task.'}]
        self.ok('answers', '--items-file', self.items(original))
        self.assertIn(original[0]['answer'], self.ok('goal', '--items-file', self.items([])))
        self.refused('answers', '--items-file', self.items([{'question': 'Which key?', 'answer': '$GITHUB_TOKEN'}]))
        self.assertIn(original[0]['answer'], self.ok('goal', '--items-file', self.items([])))
        self.cwd = self.other
        self.assertNotIn(original[0]['answer'], self.ok('goal', '--items-file', self.items([])))
        self.cwd = self.repo
        self.ok('answers', '--items-file', self.items([]))
        self.assertNotIn(original[0]['answer'], self.ok('goal', '--items-file', self.items([])))
        self.ok('answers', '--items-file', self.items(original))
        self.ok('stop', '--all')
        self.ok('start')
        self.assertNotIn(original[0]['answer'], self.ok('goal', '--items-file', self.items([])))

    def test_answers_validate_both_fields_and_clear_on_replacing_an_expired_lease(self):
        self.ok('start')
        pair = {'question': 'Which task?', 'answer': 'Preserve\nits priority'}
        self.ok('answers', '--items-file', self.items([pair]))
        for invalid in ({'question': 'Which task?'}, dict(pair, extra=True), dict(pair, question='x' * 201),
                        dict(pair, answer='x' * 301), dict(pair, question='$GITHUB_TOKEN'),
                        dict(pair, answer=17)):
            self.refused('answers', '--items-file', self.items([invalid]))
        self.refused('answers', '--items-file', self.items([pair] * 21))
        self.assertIn('Preserve', self.ok('goal', '--items-file', self.items([])))
        self.clock += 8 * 3600
        self.ok('start')
        self.assertNotIn('Preserve', self.ok('goal', '--items-file', self.items([])))

    def test_invalid_registry_is_left_untouched_and_does_not_block_explicit_start(self):
        self.registry.write_bytes(b'{"version":1,"version":1,"repositories":{}}')
        os.chmod(self.registry, 0o600)
        previous = self.registry.read_bytes()
        self.assertIn('unreadable', self.refused('repos', 'list'))
        self.refused('repos', 'add')
        self.assertEqual(self.registry.read_bytes(), previous)
        self.ok('start')

    def test_coordinator_replacement_and_checkout_states(self):
        self.ok('repos', 'add')
        first = '11111111-1111-1111-1111-111111111111'
        second = '22222222-2222-2222-2222-222222222222'
        self.refused('repos', 'coordinator', '--host', 'codex', '--session', 'made-up')
        self.ok('repos', 'coordinator', '--host', 'codex', '--session', first)
        self.ok('start')
        self.assertIn('replaced', self.ok('repos', 'coordinator', '--host', 'codex', '--session', second))
        self.assertEqual(json.loads(self.ok('repos', 'list', '--json'))[0]['coordinator']['session'], second)
        self.check(paths=['README.md'])
        self.ok('stop', '--all')
        self.repo.rename(self.home / 'moved')
        self.cwd = self.home
        self.assertIn('missing checkout', self.ok('repos', 'list'))
        self.refused('repos', 'coordinator', '--repo', str(self.repo), '--clear')
        self.ok('repos', 'remove', '--name', self.repo.name)
        self.assertEqual(json.loads(self.ok('repos', 'list', '--json')), [])

    def test_desktop_coordinator_and_install(self):
        first = '11111111-1111-1111-1111-111111111111'
        second = '22222222-2222-2222-2222-222222222222'
        desktop = 'local_' + second
        command = ('repos', 'coordinator', '--host', 'claude-code', '--session', first)
        self.ok('repos', 'add')
        env = {'CLAUDE_CODE_SESSION_ID': first, 'CLAUDE_CODE_HOST_SESSION_ID': desktop}
        with patch.dict(os.environ, env, clear=True):
            self.ok(*command, '--install', 'claudealt')
        with patch.dict(os.environ, {}, clear=True):
            self.ok(*command, '--install', 'claudealt')
            coord = json.loads(self.ok('repos', 'list', '--json'))[0]['coordinator']
            self.assertEqual((coord['install'], coord['session']), ('claudealt', desktop))
            self.assertIn('claudealt', self.ok('repos', 'list'))
            self.refused(*command, '--install', '/example/config')
            self.refused(*command, '--install', 'codexalt')
            self.refused('repos', 'coordinator', '--clear', '--install', 'claudealt')
            self.assertIn('replaced', self.ok(*command, '--install', 'claudeother'))
            coord = json.loads(self.ok('repos', 'list', '--json'))[0]['coordinator']
            self.assertEqual((coord['install'], coord['session']), ('claudeother', first))

    def test_registry_requires_a_valid_install_field(self):
        self.ok('repos', 'add')
        self.ok('repos', 'coordinator', '--host', 'codex', '--session',
                '11111111-1111-1111-1111-111111111111')
        registry = json.loads(self.registry.read_text())
        coord = next(iter(registry['repositories'].values()))['coordinator']
        coord.pop('install', None)
        self.registry.write_text(json.dumps(registry))
        self.refused('repos', 'list')
        for invalid in ('/example/config', 'claudealt', 123):
            coord['install'] = invalid
            self.registry.write_text(json.dumps(registry))
            self.refused('repos', 'list')
        coord['install'] = None
        self.registry.write_text(json.dumps(registry))
        self.assertIsNone(json.loads(self.ok('repos', 'list', '--json'))[0]['coordinator']['install'])

    def test_remove_by_checkout_path_when_the_registered_folder_is_missing(self):
        self.ok('repos', 'add')
        self.repo.rename(self.home / 'moved')
        self.cwd = self.home
        self.ok('repos', 'remove', '--repo', str(self.repo))
        self.assertEqual(json.loads(self.ok('repos', 'list', '--json')), [])

    def test_capacity_refuses_an_extra_registration_and_preserves_the_file(self):
        from hashlib import sha256

        entries = {}
        for n in range(32):
            path = self.home / f'repo-{n}'
            (path / '.git').mkdir(parents=True)
            entries[sha256(str(path).encode()).hexdigest()] = dict(name=path.name, checkout=str(path), coordinator=None)
        self.registry.write_text(json.dumps(dict(version=1, repositories=entries)))
        self.registry.chmod(0o600)
        original = self.registry.read_bytes()
        self.assertIn('at most 32', self.refused('repos', 'add'))
        self.assertEqual(self.registry.read_bytes(), original)
        self.assertEqual(len(json.loads(self.ok('repos', 'list', '--json'))), 32)

    def test_unsafe_registry_modes_links_and_contents_are_preserved(self):
        valid = b'{"version":1,"repositories":{}}'
        for value in (b'', b'[]', b'{"version":true,"repositories":{}}',
                      b'{"version":1,"repositories":{},"extra":true}', b' ' * 65537):
            self.registry.write_bytes(value)
            self.registry.chmod(0o600)
            self.refused('repos', 'list')
            self.refused('repos', 'add')
            self.assertEqual(self.registry.read_bytes(), value)
        self.registry.write_bytes(valid)
        self.registry.chmod(0o644)
        self.refused('repos', 'add')
        self.registry.chmod(0o600)
        linked = self.root / 'linked'
        os.link(self.registry, linked)
        self.refused('repos', 'list')
        self.refused('repos', 'add')
        self.registry.unlink()
        self.registry.symlink_to(linked)
        self.refused('repos', 'list')
        self.refused('repos', 'add')
        self.assertTrue(self.registry.is_symlink())
        self.assertEqual(linked.read_bytes(), valid)

    def test_mismatched_identity_is_reported_without_repair(self):
        self.ok('repos', 'add')
        value = json.loads(self.registry.read_text())
        entry = value['repositories'].popitem()[1]
        value['repositories']['a' * 64] = entry
        self.registry.write_text(json.dumps(value))
        before = self.registry.read_bytes()
        self.assertIn('identity mismatch', self.ok('repos', 'list'))
        for command in (('add',), ('remove',), ('remove', '--name', self.repo.name), ('coordinator', '--clear')):
            self.assertIn('identity mismatch', self.refused('repos', *command))
        self.assertEqual(self.registry.read_bytes(), before)

    def test_registry_requires_coordinator_mode_and_a_known_registered_checkout(self):
        self.refused('repos', 'add', '--repo', str(self.home / 'missing'))
        self.refused('repos', 'remove')
        self.refused('repos', 'remove', '--name', 'missing')
        self.refused('repos', 'coordinator', '--clear')
        self.ok('repos', 'add')
        self.refused('repos', 'coordinator', '--session', '11111111-1111-1111-1111-111111111111')
        self.refused('repos', 'coordinator', '--host', 'antigravity', '--session', 'local_A123456789012345')
        self.ok('repos', 'coordinator', '--host', 'claude-code', '--session', 'local_A123456789012345')
        self.ok('repos', 'coordinator', '--clear')
        self.assertIsNone(json.loads(self.ok('repos', 'list', '--json'))[0]['coordinator'])
        with patch.dict(os.environ, {'FNL_RUN_ROLE': 'worker', 'FNL_DISPATCH_ID': 'd20261212-010203-1234'}):
            for command in (('list',), ('add',), ('remove',), ('coordinator', '--clear')):
                with self.assertRaises(SystemExit) as error:
                    self.invoke('repos', *command)
                self.assertEqual(error.exception.code, 125)

    def test_pin_log_decision_scope_and_return_report(self):
        self.ok('repos', 'add')
        self.ok('repos', 'add', '--repo', str(self.other))
        self.ok('start', '--repo', str(self.repo), '--repo', str(self.other))
        head = 'a' * 40
        self.check(['gh', 'pr', 'merge', '1', '--repo', 'example/demo', '--match-head-commit', head])
        decision = ('log', '--kind', 'decision', '--project', 'demo', '--topic', 'choice', '--precedents', '0',
                    *ROWS['park yes'][0])
        identifier = self.ok(*decision).strip()
        self.cwd = self.other
        self.refused('log', '--kind', 'merge', '--pr', '1', '--head', head)
        self.refused(*decision, '--decision', identifier)
        self.ok('log', '--kind', 'parked', '--note', 'Waiting for tests')
        self.cwd = self.repo
        self.ok('log', '--kind', 'merge', '--pr', '1', '--head', head)
        self.cwd = self.home
        report = self.ok('stop', '--all')
        first, second = report.split('Repository: ')[1:]
        self.assertIn(self.repo.name, first)
        self.assertIn(head, first)
        self.assertIn(identifier, first)
        self.assertIn(self.other.name, second)
        self.assertIn('Waiting for tests', second)
        self.ok('review', '--decision', identifier, 'kept')

    def test_review_consumers_use_coverage_and_the_pull_request_target(self):
        self.clock = time.time()
        self.ok('start')
        self.load()
        import away_lease
        from tests.test_merge_check_fallback import mc

        # Exercise their lease and identity readers, without querying a forge or a live review configuration.
        checkout = self.home / 'unknown'
        checkout.mkdir()
        (checkout / '.git').symlink_to(self.repo / '.git')
        head = 'a' * 40
        for cwd, repo, covered in ((self.repo, 'example/demo', True), (self.repo, 'example/other', False),
                                   (self.other, 'example/other', False), (checkout, 'example/demo', False),
                                   (self.home, 'example/demo', False)):
            with self.subTest(cwd=cwd, repo=repo), patch('os.getcwd', return_value=str(cwd)), \
                    patch('review_config.host_text', return_value=''), \
                    patch('review_config.security_fallback', return_value=False), \
                    patch.object(mc, 'open_fallback', return_value=(True, 'covered')):
                self.assertEqual(mc.fallback({}, 'codex', {'authors': ['codex']}, None, {}, repo=repo)[0], covered)
                self.assertEqual(away_lease.record_merge_ok(f'github.com/{repo}', 1, head, time.time()), covered)
        receipts = json.loads((self.state / 'merge-ok.json').read_text())
        self.assertEqual([entry['repo'] for entry in receipts], ['github.com/example/demo'])
