"""Exercise project Git setup on synthetic repositories with a synthetic global config."""
import base64
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/setup/scripts'
sys.path.insert(0, str(SCRIPTS))
import git_setup
import checkup

# select-tests: reads skills/setup/references/features/git.md
# select-tests: reads skills/setup/references/default.md
# select-tests: reads skills/setup/references/core.md
# select-tests: reads skills/setup/references/check.md


class GitSetupTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.home = account(self, self.base / 'home')
        self.env = {'HOME': str(self.home), 'PATH': '/usr/bin:/bin', 'GIT_CONFIG_NOSYSTEM': '1'}
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('config', '--local', 'user.name', 'Fixture')
        self.git('config', '--local', 'user.email', 'fixture@example.com')
        self.write('original.txt')
        self.write('.gitignore', '# keep this line\n*.artifact\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'Initial fixture')
        self.initial = self.git('rev-parse', 'HEAD')
        self.config = self.repo / '.git/config'
        self.exclude = self.repo / '.git/info/exclude'
        self.hook = self.repo / '.git/hooks/pre-push'

    def git(self, *args, cwd=None):
        run = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '-C', str(cwd or self.repo), *args],
                             capture_output=True, text=True, env=self.env, timeout=5)
        self.assertEqual(run.returncode, 0, (args, run.stderr))
        return run.stdout.strip()

    def write(self, name, text='fixture\n', cwd=None):
        path = (cwd or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def script(self, *args, cwd=None, name='git_setup.py', code=0):
        run = subprocess.run([sys.executable, '-I', str(SCRIPTS / name), *args], cwd=cwd or self.repo,
                             capture_output=True, text=True, env=self.env, timeout=12)
        self.assertEqual(run.returncode, code, (args, run.stdout, run.stderr))
        self.assertEqual(run.stderr, '')
        return run.stdout

    def preview(self, *args, cwd=None):
        output = self.script('preview', *args, cwd=cwd)
        return output, re.search(r'^Digest: ([0-9a-f]{64})$', output, re.M)[1]

    def apply(self, digest, *args, cwd=None, code=0):
        return self.script('apply', *args, '--yes', '--digest', digest, cwd=cwd, code=code)

    def backup(self, output):
        path = Path(json.loads(re.search(r'^Backup: (.+)$', output, re.M)[1]))
        self.assertTrue(path.is_relative_to(self.home))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        return json.loads(path.read_text())

    def snapshot(self, cwd=None):
        paths = (self.config, self.exclude, self.hook, (cwd or self.repo) / '.gitignore')
        return self.git('rev-parse', 'HEAD', cwd=cwd), [(path, path.read_bytes() if path.exists() else None)
                                                      for path in paths]

    def configure_ignores(self, contents):
        self.write('.gitignore', contents)
        self.git('add', '.gitignore')
        self.git('commit', '-qm', 'Seed ignore lines')
        return self.git('rev-parse', 'HEAD')

    def link(self, name='topic'):
        linked = self.base / name
        self.git('worktree', 'add', '-qb', name, str(linked))
        return linked

    def stale(self, missing=None, base=None):
        missing = missing or self.base / 'gone/checks.py'
        self.write('.git/hooks/pre-push', git_setup.checks.hook_text(str(missing), base))
        self.hook.chmod(0o751)
        return missing

    def test_shared_patterns_use_git_evidence_and_one_isolated_commit(self):
        paths = (
            'CLAUDE.md', 'AGENTS.md', 'GEMINI.md', '.claude/commands/test.md',
            '.claude/agents/test.md', '.claude/skills/test.md', '.agents/skills/test.md',
            '.claude-plugin/plugin.json', '.codex-plugin/plugin.json', '.antigravity-plugin/plugin.json',
            '.specify/init-options.json', '.specify/integration.json',
            '.specify/integrations/example.manifest.json', '.specify/memory/test.md', '.specify/scripts/test.sh',
            '.specify/templates/test.md', '.specify/workflows/test.md', '.specify/.gitignore', 'specs/test.md',
        )
        for path in paths:
            self.write(path)
        self.write('.finolabs/vibecode/settings.json')
        rules = [
            'CLAUDE.md', 'AGENTS.md', 'GEMINI.md', '.claude/', '.agents/', '.claude-plugin/', '.codex-plugin/',
            '.antigravity-plugin/', '.specify/init-options.json', '.specify/integration.json',
            '.specify/integrations/*.manifest.json', '.specify/memory/', '.specify/scripts/', '.specify/templates/',
            '.specify/workflows/', '.specify/.gitignore', 'specs/',
        ]
        keep = '# stay\n.finolabs/\n*.artifact\n/no-shared-file\n'
        parent = self.configure_ignores(keep + '\n'.join(rules) + '\n')
        self.write('original.txt', 'unstaged and unrelated\n')
        before = self.snapshot()
        preview, digest = self.preview()
        self.assertEqual(before, self.snapshot())
        self.assertIn('Change [ignore:8]', preview)
        self.assertNotIn('.finolabs/vibecode/settings.json', preview)
        for path in paths:
            self.assertIn(json.dumps(path), preview)
        for start, rule in enumerate(rules, 5):
            self.assertIn(f'Remove .gitignore line {start} {json.dumps(rule)}', preview)
        applied = self.apply(digest)
        self.assertEqual(self.git('log', '-1', '--format=%s'), git_setup.COMMIT)
        self.assertEqual(self.git('diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD'), '.gitignore')
        self.assertEqual(self.git('rev-parse', 'HEAD^'), parent)
        self.assertEqual((self.repo / '.gitignore').read_text(), keep)
        self.assertEqual((self.repo / 'original.txt').read_text(), 'unstaged and unrelated\n')
        self.assertEqual(self.git('diff', '--cached', '--name-only'), '')
        backup = self.backup(applied)
        self.assertEqual(base64.b64decode(backup['files'][str(self.repo / '.gitignore')]['base64']),
                         (keep + '\n'.join(rules) + '\n').encode())
        after = self.snapshot()
        self.assertIn('digest mismatch', self.apply(digest, code=2))
        self.assertEqual(self.snapshot(), after)
        _, current = self.preview()
        self.assertIn('no changes', self.apply(current))
        self.assertEqual(self.snapshot(), after)
        self.git('revert', '--no-edit', 'HEAD')
        self.assertEqual((self.repo / '.gitignore').read_bytes(), dict(before[1])[self.repo / '.gitignore'])

    def test_machine_groups_and_common_folder_in_linked_worktree(self):
        link = self.link()
        self.write('CLAUDE.local.md', cwd=link)
        self.write('.orchestration/example', cwd=link)
        self.write('.claude/settings.local.json', cwd=link)
        self.write('.claude/worktrees/example/result', cwd=link)
        self.write('AGENTS.afk.md.old', cwd=link)
        self.write('sub/.DS_Store', cwd=link)
        self.write('sub/__pycache__/cache', cwd=link)
        self.write('sub/cache.pyc', cwd=link)
        self.write('.specify/feature.json', cwd=link)
        self.exclude.write_bytes(b'# preserve bytes without final newline')
        preview, digest = self.preview(cwd=link)
        self.assertIn('Spec Kit’s .specify/.gitignore is missing', preview)
        for pattern in git_setup.MACHINE:
            self.assertIn(f'[exclude:{pattern}]', preview)
        output = self.apply(digest, cwd=link)
        self.assertEqual(self.exclude.read_bytes(),
                         b'# preserve bytes without final newline\n' + '\n'.join(git_setup.MACHINE).encode() + b'\n')
        self.assertEqual(self.git('rev-parse', 'HEAD', cwd=link), self.initial)
        self.assertEqual(self.git('config', '--local', 'pull.ff', cwd=link), 'only')
        self.assertNotIn('feature.json', self.exclude.read_text())
        backup = self.backup(output)
        self.assertEqual(base64.b64decode(backup['files'][str(self.exclude)]['base64']),
                         b'# preserve bytes without final newline')
        self.assertNotIn('exclude:*.pyc', self.script('report'))
        self.assertNotIn('exclude:.DS_Store', self.script('report'))

    def test_overlapping_root_rules_are_removed_in_one_pass_and_negations_survive(self):
        self.configure_ignores('*.md\n!AGENTS.md\nAGENTS.md\n/CLAUDE.md\n!/specs/ready.md\n')
        for path in ('CLAUDE.md', 'AGENTS.md', 'specs/ready.md'):
            self.write(path)
        output, digest = self.preview()
        self.assertNotIn('[ignore:1]', output)
        self.assertIn('"CLAUDE.md" would still be hidden by ".gitignore" line 1 "*.md"', output)
        for line in ('[ignore:3]', '[ignore:4]'):
            self.assertIn(line, output)
        self.apply(digest)
        self.assertEqual((self.repo / '.gitignore').read_text(), '*.md\n!AGENTS.md\n!/specs/ready.md\n')
        self.assertIn('Git: no changes.', self.apply(self.preview()[1]))

    def test_large_ignore_match_skips_removals_and_keeps_git_setup_available(self):
        self.configure_ignores('.claude/\n')
        self.write('.claude/agents/example.md')
        records = b''.join(f'.claude/private/f{i}\0'.encode() for i in range(16_385))
        original = git_setup.Repository.git

        def git(repo, *args, **kwargs):
            if args[:4] == ('ls-files', '-z', '--others', '--ignored'):
                return 0, records
            return original(repo, *args, **kwargs)

        with mock.patch.object(git_setup.Repository, 'git', git):
            repo = git_setup.Repository(self.repo)
            plan, _, new_ignore, _, _ = repo.plan([])
            self.assertIn('config:pull.ff', plan['chosen'])
            self.assertNotIn('ignore:1', plan['changes'])
            self.assertIsNone(new_ignore)
            self.assertIn('too many Git records to inspect', '\n'.join(plan['notes']))
            with self.assertRaises(git_setup.Refusal):
                repo.plan(['ignore:1'])

    def test_fetch_prune_uses_git_boolean_values(self):
        for value in ('yes', 'on', '1', 'false', 'invalid'):
            with self.subTest(value=value):
                self.git('config', '--local', 'fetch.prune', value)
                output = self.script('report')
                self.assertEqual('[config:fetch.prune]' in output, value in ('false', 'invalid'))
        self.git('config', '--local', 'fetch.prune', 'yes')
        self.assertNotIn('fetch.prune', self.doctor()['Git config'][1])

    def test_build_directories_are_artifacts_only_without_tracked_files(self):
        self.configure_ignores('specs/\n')
        for name in ('build', 'dist', 'target'):
            self.write(f'specs/tracked/{name}/known.txt')
            self.git('add', '-f', f'specs/tracked/{name}/known.txt')
            self.write(f'specs/tracked/{name}/new.txt')
            self.write(f'specs/generated/{name}/artifact.txt')
        self.git('commit', '-qm', 'Track source inside build-named directories')
        output = self.script('report')
        for name in ('build', 'dist', 'target'):
            self.assertIn(f'specs/tracked/{name}/known.txt', output)
            self.assertIn(f'specs/tracked/{name}/new.txt', output)
            self.assertNotIn(f'specs/generated/{name}/artifact.txt', output.split('matches shared ')[1].split(';')[0])

    def test_general_patterns_and_shared_folder_artifacts_are_kept(self):
        rules = '.DS_Store\n__pycache__/\n*.pyc\nnode_modules/\n*.log\n*.json\n'
        initial = self.configure_ignores(rules)
        for path in ('specs/.DS_Store', 'specs/run.log', '.claude/skills/s/scripts/__pycache__/m.pyc',
                     '.claude/skills/s/node_modules/a/i.js', 'debug.log', 'specs/a.json'):
            self.write(path)
        output, digest = self.preview()
        self.assertNotIn('[ignore:', output)
        self.assertIn('"specs/a.json" is hidden by ".gitignore" line 6 "*.json"', output)
        for artifact in ('specs/.DS_Store', 'specs/run.log', '__pycache__/m.pyc', 'node_modules/a/i.js'):
            self.assertNotIn(artifact, output)
        self.apply(digest)
        self.assertEqual(self.git('rev-parse', 'HEAD'), initial)
        self.assertEqual((self.repo / '.gitignore').read_text(), rules)
        self.assertEqual(self.git('check-ignore', 'debug.log'), 'debug.log')

    def test_collateral_paths_are_named_and_require_explicit_selection(self):
        rules = '*.json\n.claude/\n'
        initial = self.configure_ignores(rules)
        for path in ('specs/a.json', '.claude/settings.json', 'credentials.json',
                     '.claude/private-notes.txt', '.claude/local.txt', '.claude/nested/kept.txt'):
            self.write(path)
        self.exclude.write_text('/.claude/local.txt\n')
        self.git('config', '--local', 'core.excludesFile', 'local-ignore')
        self.write('local-ignore', '/.claude/globally-hidden.txt\n')
        self.write('.claude/globally-hidden.txt')
        self.write('.claude/nested/.gitignore', '*\n')
        output, digest = self.preview()
        self.assertIn('Keep [ignore:2]', output)
        self.assertIn('".claude/private-notes.txt"', output)
        self.assertNotIn('".claude/local.txt"', output)
        self.assertNotIn('".claude/nested/kept.txt"', output)
        self.assertNotIn('".claude/globally-hidden.txt"', output)
        self.assertNotIn('[ignore:1]', output)
        self.assertNotIn('"credentials.json"', output)
        self.apply(digest)
        self.assertEqual(self.git('rev-parse', 'HEAD'), initial)
        self.assertEqual((self.repo / '.gitignore').read_text(), rules)
        choice = ('--only', 'ignore:2')
        _, digest = self.preview(*choice)
        for index in range(21):
            self.write(f'.claude/extra-{index:02d}.txt')
        output, _ = self.preview(*choice)
        self.assertIn('22 paths', output)
        self.assertNotIn('".claude/extra-20.txt"', output)
        self.assertIn('digest mismatch', self.apply(digest, *choice, code=2))
        _, digest = self.preview(*choice)
        self.apply(digest, *choice)
        self.assertEqual((self.repo / '.gitignore').read_text(), '*.json\n')
        self.assertIn('.claude/private-notes.txt', self.git('ls-files', '--others', '--exclude-standard'))

    def test_token_bearing_paths_require_explicit_selection(self):
        rules = '.mcp.json\n.codex/\n.claude/settings.json\n'
        self.configure_ignores(rules)
        for path in ('.mcp.json', '.codex/config.toml', '.claude/settings.json'):
            self.write(path)
        output, digest = self.preview()
        for index in range(1, 4):
            self.assertIn(f'Keep [ignore:{index}]', output)
        self.assertEqual(output.count('can hold tokens'), 3)
        self.assertTrue(git_setup.token_path('.claude/settings.local.json'))
        self.apply(digest)
        self.assertEqual((self.repo / '.gitignore').read_text(), rules)

    def test_commit_timeout_uses_a_separate_undo_budget(self):
        self.configure_ignores('CLAUDE.md\n')
        self.write('CLAUDE.md')
        self.stale()
        before = self.snapshot()
        git = git_setup.Repository.git

        def expire_at_commit(repo, *args, **kwargs):
            if args[0] == 'commit':
                repo.deadline = 0
            return git(repo, *args, **kwargs)

        with mock.patch.object(git_setup.run_env, 'environment', return_value=self.env), \
                mock.patch.object(git_setup.Repository, 'git', expire_at_commit), redirect_stdout(io.StringIO()):
            repo = git_setup.Repository(self.repo)
            plan, *_ = repo.plan([])
            with self.assertRaisesRegex(git_setup.Refusal, 'inspection timed out'):
                git_setup.apply(git_setup.Repository(self.repo), [], git_setup.compact.digest(plan), True)
        self.assertEqual(before, self.snapshot())

    def test_failed_undo_names_the_changed_file_and_restores_other_targets(self):
        self.configure_ignores('CLAUDE.md\n')
        self.write('CLAUDE.md')
        self.stale()
        before = self.snapshot()
        git = git_setup.Repository.git
        replace = git_setup.replace
        before_hook = self.hook.read_bytes()

        def fail_commit(repo, *args, **kwargs):
            if args[0] == 'commit':
                raise git_setup.Refusal('fixture commit failure')
            return git(repo, *args, **kwargs)

        def fail_hook_undo(path, old, raw):
            if path == self.hook and raw == before_hook:
                raise OSError('fixture restore failure')
            replace(path, old, raw)

        output = io.StringIO()
        with mock.patch.object(git_setup.run_env, 'environment', return_value=self.env), \
                mock.patch.object(git_setup.Repository, 'git', fail_commit), \
                mock.patch.object(git_setup, 'replace', fail_hook_undo), redirect_stdout(output):
            plan, *_ = git_setup.Repository(self.repo).plan([])
            with self.assertRaisesRegex(git_setup.Refusal, 'fixture commit failure'):
                git_setup.apply(git_setup.Repository(self.repo), [], git_setup.compact.digest(plan), True)
        restored_head, restored_files = self.snapshot()
        self.assertEqual(restored_head, before[0])
        self.assertNotEqual(self.hook.read_bytes(), before_hook)
        for path, raw in restored_files:
            if path != self.hook:
                self.assertEqual(raw, dict(before[1])[path])
        backup = self.backup(output.getvalue())
        self.assertIn(str(self.hook), backup['files'])
        self.assertRegex(output.getvalue(), r'Undo incomplete[^\n]+pre-push[^\n]+Backup:')

    def test_ignored_environment_with_many_artifacts_leaves_git_setup_available(self):
        self.configure_ignores('.venv/\n')
        for index in range(2101):
            self.write(f'.venv/lib/__pycache__/{index}.pyc')
        output, digest = self.preview()
        self.assertIn('Change [config:pull.ff]', output)
        self.assertIn('Change [exclude:__pycache__/]', output)
        self.assertIn('Change [exclude:*.pyc]', output)
        self.assertIn('Change [exclude:.finolabs/]', output)
        self.write('.venv/lib/__pycache__/another.pyc')
        self.assertIn('Git: applied.', self.apply(digest))
        rows = self.doctor()
        self.assertEqual(rows['Git shared files'][0], 'ok')
        self.assertEqual(rows['Git machine-local files'][0], 'ok')

    def test_effective_pull_rebase_keeps_fast_forward_only_unselected(self):
        self.git('config', '--global', 'pull.rebase', 'yes')
        output, digest = self.preview()
        self.assertIn('Keep [config:pull.ff]', output)
        self.assertIn('pull.rebase is true', output)
        self.apply(digest)
        self.assertNotIn('pull.ff', self.git('config', '--local', '--name-only', '--list').splitlines())
        choice = ('--only', 'config:pull.ff')
        self.apply(self.preview(*choice)[1], *choice)
        self.assertEqual(self.git('config', '--local', 'pull.ff'), 'only')

    def test_preview_discloses_unsigned_commit_without_user_hooks(self):
        self.configure_ignores('CLAUDE.md\n')
        self.write('CLAUDE.md')
        output, _ = self.preview()
        self.assertIn('unsigned', output)
        self.assertIn('no user commit hooks', output)

    def test_advanced_preview_selects_one_line_and_preserves_raw_line_endings(self):
        self.configure_ignores('# retain\n\nCLAUDE.md\nAGENTS.md\n')
        self.git('config', '--local', 'core.autocrlf', 'true')
        (self.repo / '.gitignore').write_bytes(b'# retain\r\n\r\nCLAUDE.md\r\nAGENTS.md\r\n')
        self.write('CLAUDE.md')
        self.write('AGENTS.md')
        key = ('--only', 'ignore:3')
        output, digest = self.preview(*key)
        self.assertIn('Change [ignore:3]', output)
        self.assertIn('Keep [ignore:4]', output)
        self.apply(digest, *key)
        self.assertEqual((self.repo / '.gitignore').read_bytes(), b'# retain\r\n\r\nAGENTS.md\r\n')

    def test_non_root_ignore_sources_are_reported_without_editing_them(self):
        nested = self.write('.claude/.gitignore', 'settings.json\n')
        self.write('.claude/settings.json')
        self.write('AGENTS.md')
        self.exclude.write_text('AGENTS.md\n')
        preview, digest = self.preview()
        self.assertIn('".claude/settings.json" is hidden by ".claude/.gitignore" line 1', preview)
        self.assertIn('"AGENTS.md" is hidden by ".git/info/exclude" line 1', preview)
        self.assertNotIn('Change [ignore:', preview)
        self.apply(digest)
        self.assertEqual(nested.read_text(), 'settings.json\n')
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.initial)

    def test_only_picked_config_overrides_different_local_and_inherited_values(self):
        self.git('config', '--global', 'pull.ff', 'true')
        self.git('config', '--local', 'fetch.prune', 'false')
        self.git('config', '--local', '--add', 'fetch.prune', 'no')
        preview, digest = self.preview()
        self.assertIn('Keep [config:pull.ff]', preview)
        self.assertIn('Keep [config:fetch.prune]', preview)
        self.assertIn('"false"', preview)
        self.assertIn('"no"', preview)
        self.assertNotIn('[exclude:.DS_Store]', preview)
        self.assertNotIn('[exclude:__pycache__/]', preview)
        self.assertNotIn('[exclude:*.pyc]', preview)
        global_config = self.home / '.gitconfig'
        inherited = global_config.read_bytes()
        self.apply(digest)
        self.assertEqual(self.git('config', 'pull.ff'), 'true')
        self.assertEqual(self.git('config', 'fetch.prune'), 'no')
        for key in ('rerere.enabled', 'push.autoSetupRemote', 'merge.conflictStyle'):
            self.assertEqual(self.git('config', '--local', key), git_setup.CONFIG[key])
        selected = ('--only', 'config:pull.ff', '--only', 'config:fetch.prune')
        preview, digest = self.preview(*selected)
        self.assertEqual(preview.count('Change ['), 2)
        backup = self.backup(self.apply(digest, *selected))
        self.assertEqual(backup['local_config'], {'pull.ff': [], 'fetch.prune': ['false', 'no']})
        self.assertEqual(self.git('config', '--local', 'pull.ff'), 'only')
        self.assertEqual(self.git('config', '--local', '--get-all', 'fetch.prune'), 'true')
        self.assertEqual(global_config.read_bytes(), inherited)
        for key, values in backup['local_config'].items():
            self.git('config', '--local', '--unset-all', key)
            for value in values:
                self.git('config', '--local', '--add', key, value)
        self.assertEqual(self.git('config', 'pull.ff'), 'true')
        self.assertEqual(self.git('config', '--local', '--get-all', 'fetch.prune'), 'false\nno')

    def test_conflict_style_falls_back_before_git_2_35(self):
        git = git_setup.Repository.git

        def older(repo, *args, **kwargs):
            return (0, b'git version 2.34.7\n') if args == ('--version',) else git(repo, *args, **kwargs)

        with mock.patch.object(git_setup.run_env, 'environment', return_value=self.env), \
                mock.patch.object(git_setup.Repository, 'git', older), mock.patch('builtins.print'):
            plan, *_ = git_setup.Repository(self.repo).plan(['config:merge.conflictStyle'])
            self.assertEqual(plan['config']['merge.conflictStyle'][0], 'diff3')
            git_setup.apply(git_setup.Repository(self.repo), ['config:merge.conflictStyle'],
                            git_setup.compact.digest(plan), True)
        self.assertEqual(self.git('config', '--local', 'merge.conflictStyle'), 'diff3')

    def test_worktree_override_is_kept_and_local_write_rolls_back_if_it_cannot_win(self):
        link = self.link()
        self.git('config', '--local', 'extensions.worktreeConfig', 'true')
        self.git('config', '--worktree', 'pull.ff', 'false', cwd=link)
        preview, _ = self.preview(cwd=link)
        self.assertIn('Keep [config:pull.ff]', preview)
        self.assertIn('config.worktree', preview)
        choices = ('--only', 'config:pull.ff', '--only', 'config:fetch.prune')
        _, digest = self.preview(*choices, cwd=link)
        self.assertIn('higher-precedence Git value', self.apply(digest, *choices, cwd=link, code=2))
        self.assertEqual(self.git('config', '--worktree', 'pull.ff', cwd=link), 'false')
        self.assertEqual(self.git('config', '--local', '--name-only', '--list').splitlines().count('pull.ff'), 0)
        self.assertEqual(self.git('config', '--local', '--name-only', '--list').splitlines().count('fetch.prune'), 0)

    def test_foreign_hooks_and_hooks_path_are_reported_and_kept(self):
        foreign = self.write('.git/hooks/pre-push', '#!/bin/sh\nexit 0\n').read_bytes()
        report = self.script('report')
        self.assertIn('foreign pre-push hook', report)
        self.apply(self.preview()[1])
        self.assertEqual(self.hook.read_bytes(), foreign)
        missing = self.stale()
        old = self.hook.read_bytes()
        self.git('config', '--global', 'core.hooksPath', 'elsewhere')
        report = self.script('report')
        self.assertIn('core.hooksPath is set to "elsewhere"', report)
        self.assertNotIn(str(missing), report)
        self.assertIn('selected change is unavailable', self.script('preview', '--only', 'hook', code=2))
        self.assertEqual(self.hook.read_bytes(), old)

    def test_stale_hook_only_changes_script_and_backs_up_its_bytes_and_mode(self):
        link = self.link()
        missing = self.stale(base='origin/main')
        before = self.hook.read_bytes()
        key = ('--only', 'hook')
        preview, digest = self.preview(*key, cwd=link)
        self.assertIn(json.dumps(str(missing)), preview)
        output = self.apply(digest, *key, cwd=link)
        after = self.hook.read_bytes()
        self.assertEqual(after, before.replace(os.fsencode(missing), os.fsencode(ROOT / 'skills/verify/scripts/checks.py')))
        self.assertEqual(self.hook.stat().st_mode & 0o777, 0o751)
        backup = self.backup(output)['files'][str(self.hook)]
        self.assertEqual(backup['mode'], 0o751)
        self.hook.write_bytes(base64.b64decode(backup['base64']))
        self.assertEqual(before, self.hook.read_bytes())

    def test_consent_is_exact_and_stale_inputs_refuse_before_writing(self):
        preview, digest = self.preview()
        before = self.snapshot()
        for args in (('apply',), ('apply', '--digest', digest), ('apply', '--yes', '--digest', digest[:12]),
                     ('apply', '--yes', '--digest', '0' * 64), ('apply', '--only', 'config:pull.ff',
                                                               '--yes', '--digest', digest)):
            self.assertIn('digest', self.script(*args, code=2))
            self.assertEqual(before, self.snapshot())
        self.exclude.write_bytes(b'# changed after preview\n')
        before = self.snapshot()
        self.assertIn('digest mismatch', self.apply(digest, code=2))
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.home / '.finolabs').exists())

    def test_index_and_dirty_ignore_refuse_the_ignore_change(self):
        self.write('CLAUDE.md')
        self.configure_ignores('CLAUDE.md\n')
        key = ('--only', 'ignore:1')
        digest = self.preview(*key)[1]
        self.write('staged.txt')
        self.git('add', 'staged.txt')
        before = self.snapshot()
        self.assertIn('index holds staged files', self.apply(digest, *key, code=2))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.git('diff', '--cached', '--name-only'), 'staged.txt')
        self.git('commit', '-qm', 'Commit unrelated fixture')
        digest = self.preview(*key)[1]
        self.write('.gitignore', 'CLAUDE.md\n# dirty\n')
        before = self.snapshot()
        self.assertIn('.gitignore has other uncommitted changes', self.apply(digest, *key, code=2))
        self.assertEqual(before, self.snapshot())

    def test_untracked_or_filtered_gitignore_cannot_be_committed(self):
        self.write('CLAUDE.md')
        self.configure_ignores('CLAUDE.md\n')
        self.write('.gitattributes', '.gitignore filter=fixture\n')
        key = ('--only', 'ignore:1')
        self.assertIn('.gitignore has a Git filter', self.script('preview', *key, code=2))
        self.git('rm', '--cached', '.gitignore')
        self.assertIn('.gitignore is untracked', self.script('preview', *key, code=2))

    def test_exclude_coverage_requires_real_patterns_for_nested_artifacts(self):
        self.exclude.write_text(' CLAUDE.local.md\n/.DS_Store\n')
        self.write('sub/.DS_Store')
        self.write('CLAUDE.local.md')
        preview, digest = self.preview()
        self.assertIn('Change [exclude:.DS_Store]', preview)
        self.assertIn('Change [exclude:CLAUDE.local.md]', preview)
        self.apply(digest)
        self.assertTrue(self.exclude.read_text().startswith(' CLAUDE.local.md\n/.DS_Store\n'))
        self.assertIn('Git: no changes.', self.apply(self.preview()[1]))

    def test_unavailable_has_a_reason(self):
        self.assertIn('no Git repository', self.script('report', cwd=self.home, code=2))
        mode = self.repo.stat().st_mode & 0o777
        try:
            self.repo.chmod(0o555)
            self.assertIn('read-only checkout', self.script('report', code=2))
        finally:
            self.repo.chmod(mode)
        self.git('checkout', '--detach')
        self.assertIn('detached HEAD', self.script('report', code=2))

    def doctor(self, cwd=None):
        before = self.snapshot(cwd=cwd)
        output = json.loads(self.script('--json', cwd=cwd, name='checkup.py'))
        self.assertEqual(before, self.snapshot(cwd=cwd))
        return {row['check']: (row['status'], row['reason']) for row in output['setup']}

    def test_doctor_from_linked_worktree_reports_every_git_finding(self):
        merged = self.link('merged-topic')
        ahead = self.link('ahead-topic')
        self.write('original.txt', 'incoming\n', cwd=ahead)
        self.git('commit', '-qam', 'Change file upstream', cwd=ahead)
        self.git('update-ref', 'refs/remotes/origin/main', self.git('rev-parse', 'HEAD', cwd=ahead))
        self.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        self.git('branch', '-m', 'nondefault')
        self.write('original.txt', 'local work\n')
        self.write('.gitignore', 'CLAUDE.md\n', cwd=merged)
        self.write('CLAUDE.md', cwd=merged)
        self.write('CLAUDE.local.md', cwd=merged)
        self.write('sub/cache.pyc', cwd=merged)
        self.git('add', 'CLAUDE.local.md', cwd=merged)
        stale = self.stale()
        rows = self.doctor(cwd=merged)
        for row, parts in {
            'Git shared files': ('CLAUDE.md', '.gitignore', 'line 1', '/setup project'),
            'Git machine-local files': ('CLAUDE.local.md', 'tracked', 'sub/cache.pyc', 'unhidden', '/setup project'),
            'Git main checkout': ('nondefault', 'origin/main', 'fast-forward', 'uncommitted'),
            'Git merged worktrees': ('refs/heads/merged-topic', 'worktree_sweep.py list'),
            'Git pre-push hook': (str(stale), 'missing', '/setup project'),
            'Git config': ('pull.ff', 'fetch.prune', 'rerere.enabled', 'push.autoSetupRemote', 'merge.conflictStyle'),
        }.items():
            with self.subTest(row=row):
                self.assertEqual(rows[row][0], 'warn', rows)
                for part in parts:
                    self.assertIn(part, rows[row][1])
        self.assertFalse((self.home / '.finolabs').exists())

    def test_doctor_failed_read_is_unverified(self):
        self.hook.symlink_to(self.base / 'missing')
        rows = self.doctor()
        self.assertEqual(rows['Git pre-push hook'][0], 'unverified')
        self.assertIn('inspection failed', rows['Git pre-push hook'][1])
        self.assertIn('/setup verify', rows['Git pre-push hook'][1])
        self.assertEqual(rows['Git main checkout'][0], 'unverified')
        self.assertIn('default branch could not be read', rows['Git main checkout'][1])

    def test_ignore_read_warning_cannot_become_a_clean_doctor_row(self):
        original = git_setup.checks.git_run

        def warning(repo, *args, **kwargs):
            if args[0] == 'check-ignore':
                return subprocess.CompletedProcess(args, 1, b'', b'warning: unable to read an ignore file\n')
            return original(repo, *args, **kwargs)

        self.write('CLAUDE.md')
        with mock.patch.object(git_setup.run_env, 'environment', return_value=self.env), \
                mock.patch.object(git_setup.checks, 'git_run', side_effect=warning):
            rows = {name: status for name, status, _ in git_setup.doctor_rows(git_setup.Repository(self.repo))}
        self.assertEqual(rows['Git shared files'], 'unverified')
        self.assertEqual(rows['Git machine-local files'], 'unverified')

    def test_doctor_reads_the_main_index_without_locking_and_distinguishes_blockers(self):
        link = self.link()
        self.write('original.txt', 'incoming\n', cwd=link)
        self.write('new-dir/from-upstream.txt', cwd=link)
        self.git('add', '.', cwd=link)
        self.git('commit', '-qm', 'Incoming fixture files', cwd=link)
        self.git('update-ref', 'refs/remotes/origin/main', self.git('rev-parse', 'HEAD', cwd=link))
        self.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        lock = self.write('.git/index.lock', 'Fixture lock\n')
        self.write('unrelated-new.txt')
        self.assertEqual(self.doctor(cwd=link)['Git main checkout'][0], 'ok')
        self.write('new-dir')
        self.assertEqual(self.doctor(cwd=link)['Git main checkout'][0], 'warn')
        self.assertEqual(lock.read_text(), 'Fixture lock\n')

    def test_doctor_wall_limit_reports_inspection_failure(self):
        from project_progress import ProgressTimeout

        with mock.patch.object(git_setup, 'doctor_rows', side_effect=ProgressTimeout):
            self.assertEqual(checkup.git_rows(self.repo), [
                {'check': 'Git', 'status': 'unverified',
                 'reason': 'Review /setup project: inspection failed (ProgressTimeout)'}])
