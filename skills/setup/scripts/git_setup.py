#!/usr/bin/env python3
"""Report, preview and apply the project Git settings."""
import argparse
import base64
from contextlib import contextmanager
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
from fnmatch import fnmatchcase
from itertools import chain
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import checks_setup as checks
import compact_setup as compact
import data_root as dr
import git_metadata
import run_env

PLUGIN = Path(__file__).resolve().parents[3]
STATE = 'state/git-setup/backups'
COMMIT = 'Unignore shared project files'
CONFIG = {
    'pull.ff': 'only',
    'fetch.prune': 'true',
    'rerere.enabled': 'true',
    'push.autoSetupRemote': 'true',
    'merge.conflictStyle': 'zdiff3',
}
CONFIG_KEYS = {key.lower(): key for key in (*CONFIG, 'core.hooksPath')}
CONFIG_RE = '^(' + '|'.join(re.escape(key) for key in CONFIG_KEYS) + ')$'
SHARED = (
    'CLAUDE.md', 'AGENTS.md', 'GEMINI.md', '.claude/settings.json',
    '.claude/commands/', '.claude/agents/', '.claude/skills/', '.agents/skills/', '.codex/',
    '.claude-plugin/', '.codex-plugin/', '.antigravity-plugin/', '.mcp.json',
    '.specify/init-options.json', '.specify/integration.json',
    ':(glob).specify/integrations/*.manifest.json', '.specify/memory/', '.specify/scripts/',
    '.specify/templates/', '.specify/workflows/', '.specify/.gitignore', 'specs/',
)
MACHINE = {
    '.finolabs/': ':(glob)**/.finolabs/**',
    '.orchestration/': ':(glob)**/.orchestration/**',
    'CLAUDE.local.md': ':(glob)**/CLAUDE.local.md',
    '.claude/settings.local.json': '.claude/settings.local.json',
    '.claude/worktrees/': '.claude/worktrees/',
    'AGENTS.afk.md*': ':(glob)**/AGENTS.afk.md*',
    '.DS_Store': ':(glob)**/.DS_Store',
    '__pycache__/': ':(glob)**/__pycache__/**',
    '*.pyc': ':(glob)**/*.pyc',
}
CREATED = {'.finolabs/', 'CLAUDE.local.md', '.claude/settings.local.json', 'AGENTS.afk.md*'}
ARTIFACTS = ('node_modules/', '.venv/', '.cache/', '.pytest_cache/',
             '.mypy_cache/', '.ruff_cache/', '*.log', '*.pyo', '*.o', '*.class', '*.artifact')
BUILD_DIRS = {'build', 'dist', 'target'}
MAX_PATHS = 4096
DISPLAY_PATHS = 20
MACHINE_SCAN_SECONDS = 1
UNDO_SECONDS = 10
BOM = b'\xef\xbb\xbf'
COPY = 'Paths, ignore lines and current Git config values shown here enter the host model’s context.'


class Refusal(ValueError):
    """A fixed refusal message or one containing only selected Git evidence."""


class RecordLimit(Refusal):
    """The bounded Git inspection cannot safely select ignore edits."""


def quote(value):
    return json.dumps(os.fsdecode(value), ensure_ascii=True)


def array(raw):
    if not raw:
        return []
    if not raw.endswith(b'\0'):
        raise Refusal('invalid NUL-delimited Git output')
    values = raw[:-1].split(b'\0')
    if len(values) > MAX_PATHS * 4:
        raise RecordLimit('too many Git records to inspect')
    return [os.fsdecode(value) for value in values]


def present(path):
    try:
        return path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None


def writable(path):
    info = present(path)
    return info is not None and bool(info.st_mode & 0o222) and os.access(path, os.W_OK)


@contextmanager
def target(path):
    with git_metadata.opened(path.parent, directory=True) as folder:
        yield folder, path.name


def read_target(path):
    try:
        with target(path) as (folder, name):
            return compact.read_target(folder, name)
    except FileNotFoundError:
        return None, 0o600


def file_lines(raw):
    return re.findall(rb'[^\n]*\n|[^\n]+$', raw or b'')


def machine_matches(pattern, path):
    if pattern == '.claude/settings.local.json':
        return path == pattern
    if pattern == '.claude/worktrees/':
        return path.startswith(pattern)
    *parents, basename = path.split('/')
    return pattern[:-1] in parents if pattern.endswith('/') else fnmatchcase(basename, pattern)


def names_shared(pattern, path):
    name = pattern.removeprefix('/').removesuffix('/')
    manifest = '.specify/integrations/*.manifest.json'
    if name == manifest and not pattern.endswith('/'):
        return fnmatchcase(path, manifest)
    if not name or any(marker in name for marker in '*?[\\'):
        return False
    return (path == name and not pattern.endswith('/')) or path.startswith(name + '/')


def token_path(path):
    parts = path.rstrip('/').split('/')
    return (parts[-1] == '.mcp.json' or '.codex' in parts
            or (len(parts) > 1 and parts[-2] == '.claude'
                and parts[-1] in {'settings.json', 'settings.local.json'}))


def list_paths(paths):
    names = ', '.join(map(quote, paths[:DISPLAY_PATHS]))
    return f'{names} ({len(paths)} paths total)' if len(paths) > DISPLAY_PATHS else names


class Repository:
    def __init__(self, cwd, seconds=10):
        self.root, self.gitdir, self.common = git_metadata.checkout_dirs(cwd)
        self.deadline = time.monotonic() + seconds
        self.ignore = self.root / '.gitignore'
        self.exclude = self.common / 'info/exclude'
        self.hook = self.common / 'hooks/pre-push'

    def remaining(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise Refusal('Git inspection timed out')
        return remaining

    def git(self, *args, codes=(0,), input=None, config=(), cwd=None, worktree=None):
        verb = args[0]
        if worktree is not None:
            args = (f'--git-dir={self.gitdir}', f'--work-tree={worktree}', *args)
            cwd = worktree
        result = checks.git_run(cwd or self.root, *args, input=input, config=config, timeout=self.remaining())
        if result.returncode not in codes or (verb in ('check-ignore', 'ls-files') and result.stderr):
            raise Refusal(f'git {verb} failed; review the repository and try again')
        if len(result.stdout) > checks.CAP * 8:
            if verb == 'ls-files':
                raise RecordLimit('git ls-files output is too large')
            raise Refusal(f'git {verb} output is too large')
        return result.returncode, result.stdout

    def tracked(self, patterns):
        return sorted(set(array(self.git('ls-files', '-z', '--cached', '--', *patterns)[1])))

    def ignored(self, paths, *, worktree=None, config=()):
        paths = list(dict.fromkeys(paths))
        evidence = {}
        for start in range(0, len(paths), MAX_PATHS):
            raw = b''.join(os.fsencode(path) + b'\0' for path in paths[start:start + MAX_PATHS])
            fields = array(self.git('check-ignore', '--no-index', '-v', '-z', '--stdin', input=raw,
                                    codes=(0, 1), worktree=worktree, config=config)[1])
            if len(fields) % 4:
                raise Refusal('invalid git check-ignore output')
            evidence.update((path, (source, number, pattern)) for source, number, pattern, path in
                            zip(fields[::4], fields[1::4], fields[2::4], fields[3::4]) if not pattern.startswith('!'))
        return evidence

    def shared_paths(self):
        artifacts = (*MACHINE, *ARTIFACTS)
        excludes = ['--exclude=' + pattern for pattern in artifacts]
        untracked = array(self.git('ls-files', '-z', '--others', *excludes, '--', *SHARED)[1])
        tracked = self.tracked(SHARED)
        tracked_dirs = path_prefixes(tracked)
        paths = sorted(set(untracked) | set(tracked))
        shared = [path for path in paths
                  if not any(machine_matches(pattern, path) for pattern in artifacts)
                  and not any(parent.name in BUILD_DIRS and str(parent) not in tracked_dirs
                              for parent in Path(path).parents)
                  and present(self.root / path)]
        if len(shared) > MAX_PATHS:
            raise RecordLimit('too many shared paths to inspect')
        return shared

    def machine_patterns(self, pending):
        """Find a witness per requested pattern, including in ignored directories."""
        pending = set(pending)
        found = set()
        scan_deadline = min(self.deadline, time.monotonic() + MACHINE_SCAN_SECONDS)

        def scan_error(error):
            raise error

        for folder, dirs, files in os.walk(self.root, onerror=scan_error):
            if time.monotonic() >= scan_deadline:
                return found, False
            prefix = os.path.relpath(folder, self.root)
            if prefix != '.' and ('.git' in dirs or '.git' in files):
                dirs.clear()
                continue
            if '.git' in dirs:
                dirs.remove('.git')
            for name in chain((name + '/' for name in dirs), files):
                if time.monotonic() >= scan_deadline:
                    return found, False
                path = name if prefix == '.' else prefix + '/' + name
                matches = {pattern for pattern in pending if machine_matches(pattern, path)}
                found.update(matches)
                pending.difference_update(matches)
                if not pending:
                    return found, True
            # A whole local tree is already covered by its own exclude.
            dirs[:] = [name for name in dirs if name not in ('.finolabs', '.orchestration')
                       and (prefix, name) != ('.claude', 'worktrees')]
        return found, True

    def config_values(self, key, *, local=False):
        scope = ('--local', '--no-includes') if local else ('--show-origin', '--includes')
        return array(self.git('config', '--null', *scope, '--get-all', key, codes=(0, 1))[1])

    def config_snapshot(self, *, local=False):
        scope = ('--local', '--no-includes') if local else ('--show-origin', '--includes')
        fields = array(self.git('config', '--null', *scope, '--get-regexp', CONFIG_RE, codes=(0, 1))[1])
        if not local and len(fields) % 2:
            raise Refusal('invalid git config output')
        records = (('', field) for field in fields) if local else zip(fields[::2], fields[1::2])
        values = {key: [] for key in CONFIG_KEYS.values()}
        for origin, record in records:
            name, _, value = record.partition('\n')
            if name not in CONFIG_KEYS:
                raise Refusal('invalid git config key')
            values[CONFIG_KEYS[name]].append(value if local else (origin, value))
        return values

    def configuration(self, effective, *, include_local=False):
        raw = self.git('--version')[1]
        match = re.match(rb'git version (\d+)\.(\d+)', raw)
        if match is None:
            raise Refusal('Git version could not be read')
        style = 'zdiff3' if tuple(map(int, match.groups())) >= (2, 35) else 'diff3'
        local = self.config_snapshot(local=True) if include_local else {}
        return {key: (wanted, effective[key], local.get(key, []))
                for key, wanted in {**CONFIG, 'merge.conflictStyle': style}.items()}

    def config_matches(self, key, wanted, current):
        if not current:
            return False
        if current[-1][1] == wanted:
            return True
        return key == 'fetch.prune' and self.git('config', '--type=bool', '--get', key,
                                                codes=(0, 1, 128))[1] == b'true\n'

    def hook_state(self, hooks_paths):
        if hooks_paths:
            return (None, 0), None, 'core.hooksPath is set to ' + ', '.join(quote(value) for _, value in hooks_paths)
        old = read_target(self.hook)
        stale = checks.stale_hook(old[0])
        if stale is not None:
            return old, stale, None
        if old[0] is not None and not checks.ours(old[0]):
            return old, None, 'foreign pre-push hook'
        if old[0] is not None:
            return old, None, None
        return old, None, 'no pre-push hook; install it in /setup verify'

    def line_removals(self, shared, evidence, raw, local_excludes, only):
        lines = file_lines(raw)
        root_hidden = [path for path in shared if evidence.get(path, ('',))[0] == '.gitignore']
        candidates = {}
        if not root_hidden:
            return candidates, {}
        for index, raw_line in enumerate(lines):
            self.remaining()
            line = raw_line.removeprefix(BOM) if index == 0 else raw_line
            pattern = os.fsdecode(line.rstrip(b'\r\n '))
            if not pattern or pattern.startswith(('#', '!')):
                continue
            paths = [path for path in root_hidden if names_shared(pattern, path)]
            if paths:
                matched = array(self.git('ls-files', '-z', '--others', '--ignored', '--exclude=' + pattern)[1])
                candidates[index] = (paths, set(matched))
        if not candidates:
            return candidates, {}

        paths = sorted(set(root_hidden).union(*(matched for _, matched in candidates.values())))
        hidden = self.ignored(paths)
        kept = {index + 1: line for index, line in enumerate(lines) if index not in candidates}
        remaining = self.ignored_after(sorted(hidden), b''.join(kept.values()), local_excludes)
        visible = hidden.keys() - remaining.keys() - set(shared)
        picked = {index for index in candidates if f'ignore:{index + 1}' in only}
        picked_visible = visible
        if picked and picked != candidates.keys():
            # An explicit selection can leave another matching rule in place.
            picked_paths = sorted(set().union(*(candidates[index][1] for index in picked)) & hidden.keys())
            picked_rules = b''.join(line for index, line in enumerate(lines) if index not in picked)
            picked_remaining = self.ignored_after(picked_paths, picked_rules, local_excludes)
            picked_visible = set(picked_paths) - picked_remaining.keys() - set(shared)
        removals = {index: (lines[index].rstrip(b'\r\n'), names,
                            sorted(matched & (picked_visible if index in picked else visible)),
                            any(map(token_path, (matched & hidden.keys()) | set(names))))
                    for index, (names, matched) in candidates.items()}
        original_numbers = list(kept)
        prefix_lines = local_excludes.count(b'\n')
        shadowed = {}
        for path in root_hidden:
            source, number, pattern = remaining.get(path, ('', '', ''))
            if source == '.gitignore' and int(number) > prefix_lines:
                shadowed[path] = (source, str(original_numbers[int(number) - prefix_lines - 1]), pattern)
        return removals, shadowed

    def ignored_after(self, paths, root_rules, local_excludes):
        # Replay Git's ignore lookup in a private directory skeleton. It uses the original
        # Git metadata and copies only per-directory ignore rules, never candidate file data.
        # Put the added info/exclude lines before root rules to keep their lower precedence.
        if local_excludes and root_rules.startswith(BOM):
            rules = BOM + local_excludes + root_rules[len(BOM):]
        else:
            rules = local_excludes + root_rules
        external = array(self.git('config', '--null', '--path', '--get', 'core.excludesFile', codes=(0, 1))[1])
        config = ()
        if external and external[0] and not os.path.isabs(external[0]):
            config = (f'core.excludesFile={self.root / external[0]}',)
        with tempfile.TemporaryDirectory(prefix='git-setup-') as directory:
            worktree = Path(directory)
            (worktree / '.gitignore').write_bytes(rules)
            ancestors = path_prefixes(paths)
            directories = ancestors | {path.rstrip('/') for path in paths if path.endswith('/')}
            for folder in sorted(directories, key=lambda path: path.count('/')):
                self.remaining()
                destination = worktree / folder
                destination.mkdir()
                ignore = self.root / folder / '.gitignore'
                if folder in ancestors and not ignore.is_symlink():
                    raw, _ = read_target(ignore)
                    if raw is not None:
                        (destination / '.gitignore').write_bytes(raw)
            return self.ignored(paths, worktree=worktree, config=config)

    def commit_refusal(self, existing):
        if existing[0] is None:
            return '.gitignore is missing'
        if self.git('ls-files', '-v', '--', '.gitignore')[1] != b'H .gitignore\n':
            return '.gitignore is untracked, unmerged or marked for Git to skip'
        if self.git('diff', '--cached', '--quiet', '--no-ext-diff', '--no-textconv', '--ignore-submodules=none',
                    codes=(0, 1))[0]:
            return 'the index holds staged files'
        attribute = array(self.git('check-attr', '-z', 'filter', '--', '.gitignore')[1])
        if len(attribute) != 3:
            raise Refusal('invalid git check-attr output')
        if attribute[2] not in ('unspecified', 'unset'):
            return '.gitignore has a Git filter'
        if self.git('diff', '--quiet', '--no-ext-diff', '--no-textconv', '--', '.gitignore', codes=(0, 1))[0]:
            return '.gitignore has other uncommitted changes'
        if not writable(self.ignore):
            return '.gitignore is read-only'
        return None

    def plan(self, only):
        branch = self.git('symbolic-ref', '--quiet', 'HEAD', codes=(0, 1))
        if branch[0]:
            raise Refusal('detached HEAD')
        if not all(writable(path) for path in (self.root, self.gitdir, self.common, self.common / 'config')):
            raise Refusal('read-only checkout')
        with git_metadata.opened(self.common / 'config'):
            pass  # Git reads and changes only the named values.
        head = self.git('rev-parse', '--verify', 'HEAD', codes=(0, 128))[1]
        ignore, exclude = read_target(self.ignore), read_target(self.exclude)
        tracked = self.tracked(MACHINE.values())
        exclusion_lines = {os.fsdecode(line.rstrip(b'\r\n ')) for line in file_lines(exclude[0])}
        missing = []
        for pattern in MACHINE:
            forms = {pattern, '/' + pattern} if pattern.startswith('.claude/') else {pattern}
            if pattern == '.finolabs/':
                forms = checks.EXCLUDE_FORMS
            if not exclusion_lines & forms:
                missing.append(pattern)
        inspect = set(missing) - CREATED
        found, scanned = self.machine_patterns(inspect) if inspect else (set(), True)
        candidates = {f'exclude:{pattern}': pattern for pattern in missing if pattern in CREATED | found}
        selected_excludes = b''.join(os.fsencode(pattern) + b'\n' for key, pattern in candidates.items()
                                     if not only or key in only)
        notes = [] if scanned else ['Machine-local artifact scan reached its time limit.']
        shared, evidence = [], {}
        try:
            shared = self.shared_paths()
            evidence = self.ignored(shared)
            removals, shadowed = self.line_removals(shared, evidence, ignore[0], selected_excludes, only)
        except RecordLimit as error:
            if any(item.startswith('ignore:') for item in only):
                raise
            notes.append(f'Skipped .gitignore removal suggestions: {error}.')
            removals, shadowed = {}, {}
        effective = self.config_snapshot()
        rebase_true = self.git('config', '--type=bool', '--get', 'pull.rebase', codes=(0, 1, 128))[1] == b'true\n'
        hook, stale, hook_note = self.hook_state(effective['core.hooksPath'])
        new_hook = None
        config = self.configuration(effective, include_local=True)
        changes = {}
        for key, (wanted, current, local) in config.items():
            observed = ', '.join(f'{quote(value)} from {quote(origin)}' for origin, value in current) or 'unset'
            item = f'config:{key}'
            rebase_conflict = key == 'pull.ff' and rebase_true
            if rebase_conflict:
                observed += '; effective pull.rebase is true'
            if not self.config_matches(key, wanted, current):
                changes[item] = (f'Set local {key} to {wanted} (current: {observed})', not current and not rebase_conflict)
            else:
                notes.append(f'{key} = {wanted} (current: {observed})')
        for key, pattern in candidates.items():
            changes[key] = (f'Add {quote(pattern)} to {quote(self.exclude)}', True)
        if not present(self.root / '.specify/.gitignore') and present(self.root / '.specify'):
            notes.append('Spec Kit’s .specify/.gitignore is missing; restore it through Spec Kit setup')
        if hook_note:
            notes.append(f'Pre-push: {hook_note}')
        if stale:
            old_path, _ = stale
            new_path = checks.checked_script(PLUGIN / 'skills/verify/scripts/checks.py')
            new_hook = hook[0].replace(os.fsencode(f" -I '{old_path}' run --changed"),
                                       os.fsencode(f" -I '{new_path}' run --changed"), 1)
            changes['hook'] = (f'Repair {quote(self.hook)}: {quote(old_path)} → {quote(new_path)}', True)
        blocked = self.commit_refusal(ignore) if removals else None
        for index, (line, paths, affected, tokens) in removals.items():
            text = (f'Remove .gitignore line {index + 1} {quote(line)}; '
                    f'matches shared {list_paths(paths)}')
            if affected:
                text += f'; can expose {list_paths(affected)}'
            if tokens:
                text += '; .mcp.json, .codex/, and Claude settings can hold tokens'
            if blocked:
                notes.append(f'{text}; unavailable: {blocked}')
            else:
                changes[f'ignore:{index + 1}'] = (text, not affected and not tokens)
        if removals:
            notes.append(f'.gitignore is committed alone as {quote(COMMIT)} (unsigned, no user commit hooks). '
                         'Setup never pushes.')
        for path in shared:
            record = evidence.get(path)
            if record and (record[0] != '.gitignore' or int(record[1]) - 1 not in removals):
                notes.append(hidden_line(path, record) + '; review that ignore source by hand')
            elif path in shadowed:
                notes.append(hidden_line(path, shadowed[path], still=True) + '; review that rule by hand')
        for path in tracked:
            notes.append(f'Machine-local path {quote(path)} is tracked; review the index in /setup project')
        unknown = set(only) - changes.keys()
        if unknown:
            if blocked and any(item.startswith('ignore:') for item in unknown):
                raise Refusal(blocked)
            raise Refusal('selected change is unavailable; report again')
        selected = tuple(key for key, (_, recommended) in changes.items() if key in only or (not only and recommended))
        removed = {int(key.partition(':')[2]) - 1 for key in selected if key.startswith('ignore:')}
        new_ignore = (b''.join(line for index, line in enumerate(file_lines(ignore[0]))
                               if index not in removed) if removed else None)
        if selected_excludes and not writable(self.exclude.parent if self.exclude.parent.exists() else self.common):
            raise Refusal('read-only checkout (info/exclude)')
        if 'hook' in selected and not writable(self.hook.parent):
            raise Refusal('read-only checkout (hooks)')
        version = {
            'root': str(self.root), 'gitdir': str(self.gitdir), 'common': str(self.common),
            'head': os.fsdecode(head), 'branch': os.fsdecode(branch[1]), 'data': str(dr.consent_root()),
            'files': [(compact.content_hash(raw), mode) for raw, mode in (ignore, exclude, hook)],
            'changes': changes, 'notes': notes, 'chosen': selected, 'config': config,
            'paths': [shared, tracked], 'evidence': evidence, 'hooks_paths': effective['core.hooksPath'],
            'collateral': {index: paths for index, (_, _, paths, _) in removals.items() if paths},
        }
        return version, selected_excludes, new_ignore, new_hook if 'hook' in selected else None, (ignore, exclude, hook)


def hidden_line(path, record, *, still=False):
    source, number, pattern = record
    status = 'would still be hidden' if still else 'is hidden'
    return f'{quote(path)} {status} by {quote(source)} line {number} {quote(pattern)}'


def doctor_paths(repo):
    shared = repo.shared_paths()
    tracked = repo.tracked(MACHINE.values())
    actual = array(repo.git('ls-files', '-z', '--others', '--exclude-standard', '--', *MACHINE.values())[1])
    directories = [pattern for pattern in MACHINE if pattern.endswith('/') and (repo.root / pattern).is_dir()]
    evidence = repo.ignored([*shared, *tracked, *directories])
    hidden = [hidden_line(path, evidence[path]) for path in shared if path in evidence]
    local = [f'{quote(path)} is tracked' for path in tracked]
    local.extend(f'{quote(path)} is unhidden' for path in sorted((set(actual) | set(directories)) - evidence.keys()))
    if present(repo.root / '.specify') and not present(repo.root / '.specify/.gitignore'):
        local.append('Spec Kit’s .specify/.gitignore is missing; restore it through Spec Kit setup')
    return hidden, local


def doctor_worktrees(repo):
    script = PLUGIN / 'skills/delegate/scripts/worktree_sweep.py'
    scan = subprocess.run([sys.executable, '-I', str(script), 'list', '--local'], cwd=repo.root,
                          capture_output=True, timeout=repo.remaining(), env=run_env.environment())
    if scan.returncode or len(scan.stdout) > checks.CAP:
        raise Refusal('worktree_sweep.py list could not read the repository')
    return json.loads(scan.stdout)


def path_prefixes(paths):
    return {str(parent) for path in paths for parent in Path(path).parents if parent != Path('.')}


def fast_forward_blocked(repo, main, default):
    # Compare the forward change with the index and working tree. Even read-tree --dry-run locks the index.
    def names(verb, *args):
        return set(array(repo.git(verb, *args, cwd=main)[1]))

    def diff(*args):
        return names('diff', '--name-only', '-z', '--no-renames', '--no-ext-diff', '--no-textconv', *args, '--')

    incoming = diff('HEAD', default)
    if not incoming:
        return False
    if names('ls-files', '-z', '--unmerged'):
        return True
    pending = diff('--cached', default)
    staged = pending & diff('--cached', 'HEAD')
    unstaged = pending & names('diff-files', '--name-only', '-z', '--no-renames', '--')
    if incoming & (staged | unstaged):
        return True
    writing = diff('--diff-filter=d', 'HEAD', default)
    untracked = names('ls-files', '-z', '--others', '--exclude-standard')
    local = staged | untracked
    return bool(writing & (untracked | path_prefixes(local)) or local & path_prefixes(writing))


def doctor_main(repo, worktrees):
    main, default = Path(worktrees['main']), worktrees['default']
    if git_metadata.checkout_dirs(main) != (main, repo.common, repo.common):
        raise Refusal('the main checkout could not be identified')
    code, branch = repo.git('symbolic-ref', '--quiet', 'HEAD', codes=(0, 1), cwd=main)
    branch = None if code else os.fsdecode(branch).strip()
    problems = []
    if default and branch != default.replace('refs/remotes/origin/', 'refs/heads/', 1):
        problems.append(f'{quote(main)} is on {quote(branch) if branch else "a detached HEAD"}; expected {quote(default)}')
    elif not default:
        problems.append('default branch could not be read from origin/HEAD')
    if default and not repo.git('merge-base', '--is-ancestor', 'HEAD', default, cwd=main, codes=(0, 1))[0]:
        if fast_forward_blocked(repo, main, default):
            problems.append(f'{quote(main)} has uncommitted changes that block a fast-forward')
    return ('unverified' if not default else 'warn' if problems else 'ok'), problems


def doctor_rows(repo):
    """Read-only doctor groups as (name, status, reason), with a fix for each finding."""
    rows = []
    errors = (OSError, ValueError, subprocess.SubprocessError)

    def record(name, problems, fix, status=None):
        status = status or ('warn' if problems else 'ok')
        rows.append((f'Git {name}', status, f'{fix}: ' + ' | '.join(problems) if problems else 'no findings'))

    def failed(name, fix, error):
        record(name, [f'inspection failed ({type(error).__name__})'], fix, 'unverified')

    project = 'Review the Git row in /setup project'
    try:
        hidden, local = doctor_paths(repo)
        record('shared files', hidden, project)
        record('machine-local files', local, project)
    except errors as error:
        failed('shared files', project, error)
        failed('machine-local files', project, error)
    try:
        worktrees = doctor_worktrees(repo)
        merged = [f'{quote(row["path"])} ({quote(row["branch"])}) is merged' for row in worktrees['linked']
                  if row['merged'] is True]
        unknown = [f'{quote(row["path"])} merge status could not be read locally' for row in worktrees['linked']
                   if row['merged'] is None]
        record('merged worktrees', merged + unknown, 'Review candidates with worktree_sweep.py list',
               'unverified' if unknown else None)
    except errors as error:
        worktrees = None
        failed('merged worktrees', 'Run worktree_sweep.py list', error)
    main_fix = 'Safeguard uncommitted work, then switch to or fast-forward the default branch in the main checkout'
    if worktrees is None:
        record('main checkout', ['worktree layout could not be read'], main_fix, 'unverified')
    else:
        try:
            status, problems = doctor_main(repo, worktrees)
            record('main checkout', problems, main_fix, status)
        except errors as error:
            failed('main checkout', main_fix, error)
    try:
        effective = repo.config_snapshot()
    except errors as error:
        failed('pre-push hook', 'Review the pre-push hook in /setup verify', error)
        failed('config', project, error)
        return rows
    try:
        _, stale, note = repo.hook_state(effective['core.hooksPath'])
        if stale:
            record('pre-push hook', [f'{quote(stale[0])} is missing'], 'Preview hook repair in /setup project')
        else:
            custom = note and not note.startswith('no pre-push hook')
            record('pre-push hook', [note] if note else [], 'Review the pre-push hook in /setup verify',
                   'unverified' if custom else 'ok')
    except errors as error:
        failed('pre-push hook', 'Review the pre-push hook in /setup verify', error)
    try:
        drift = [f'{key} = {quote(current[-1][1]) if current else "unset"}; expected {wanted}'
                 for key, (wanted, current, _) in repo.configuration(effective).items()
                 if not repo.config_matches(key, wanted, current)]
        record('config', drift, project)
    except errors as error:
        failed('config', project, error)
    return rows


def save_backup(repo, plan, files):
    root = dr.consent_root()
    if root is None:
        raise Refusal('invalid data root')
    if str(root) != plan['data']:
        raise Refusal('the data root changed since the preview; preview again')
    records = {str(path): {'mode': mode, 'base64': None if raw is None else base64.b64encode(raw).decode()}
               for path, (raw, mode), chosen in files if chosen}
    previous = {key: local for key, (_, _, local) in plan['config'].items() if f'config:{key}' in plan['chosen']}
    data = {'checkout': str(repo.root), 'parent': plan['head'].strip(), 'files': records, 'local_config': previous}
    with dr.data_folder(STATE, create=True, private=True) as folder:
        if dr.consent_root() != root:
            raise Refusal('the data root changed since the preview; preview again')
        name = compact.backup_name(folder, 'git-setup.json')
        checks.write_private(folder, name, json.dumps(data, indent=2).encode() + b'\n')
    return root / STATE / name


def replace(path, old, raw):
    with target(path) as (folder, name):
        if compact.read_target(folder, name) != old:
            raise Refusal('a Git file changed since the preview; preview again')
        if raw is None:
            os.unlink(name, dir_fd=folder)
            os.fsync(folder)
        else:
            compact.write_target(folder, name, raw, old[1])


@contextmanager
def undo_on_error(repo, backup):
    steps = []
    try:
        yield steps
    except BaseException:
        incomplete = []
        for label, restore, args in reversed(steps):
            # Give each restoration a chance even if inspection or another undo timed out.
            repo.deadline = time.monotonic() + UNDO_SECONDS
            try:
                restore(*args)
            except Exception as error:
                incomplete.append(f'{label} ({type(error).__name__})')
        if incomplete:
            print('Undo incomplete. Still changed or unverified: ' + ', '.join(incomplete)
                  + '. Backup: ' + quote(backup), flush=True)
        raise


def restore_file(path, updated, previous):
    if read_target(path) != previous:
        replace(path, updated, previous[0])


def verify_unchanged_head(repo, head):
    if repo.git('rev-parse', '--verify', 'HEAD')[1] != os.fsencode(head):
        raise Refusal('HEAD changed during the commit; review the backup')


def apply(repo, only, digest, yes):
    if not yes or not re.fullmatch(r'[0-9a-f]{64}', digest or ''):
        raise Refusal('clear yes and the full preview digest required')
    with git_metadata.opened(repo.common, directory=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan, excludes, ignore, hook, old = repo.plan(only)
        if compact.digest(plan) != digest:
            raise Refusal('digest mismatch or repository changed; preview again')
        if not plan['chosen']:
            print('Git: no changes.')
            return
        backup = save_backup(repo, plan, zip((repo.ignore, repo.exclude, repo.hook), old,
                                             (ignore is not None, bool(excludes), hook is not None)))
        print('Backup: ' + quote(backup), flush=True)
        with undo_on_error(repo, backup) as undo:
            for key, (wanted, current, previous) in plan['config'].items():
                if f'config:{key}' in plan['chosen']:
                    if (repo.config_values(key, local=True) != previous or
                            repo.config_values(key) != [value for pair in current for value in pair]):
                        raise Refusal('a Git value changed since the preview; preview again')
                    undo.append((key, restore_config, (repo, key, wanted, previous)))
                    repo.git('config', '--local', '--replace-all', key, wanted)
                    if repo.config_values(key)[-1:] != [wanted]:
                        raise Refusal(f'a higher-precedence Git value still controls {key}; review its source')
            if excludes:
                raw, mode = old[1]
                original = raw or b''
                newline = b'\n' if original and not original.endswith(b'\n') else b''
                updated = original + newline + excludes, mode if raw is not None else 0o644
                undo.append((quote(repo.exclude), restore_file, (repo.exclude, updated, old[1])))
                checks.add_exclude(repo.common, compact.content_hash(raw), excludes)
            if hook is not None:
                undo.append((quote(repo.hook), restore_file, (repo.hook, (hook, old[2][1]), old[2])))
                replace(repo.hook, old[2], hook)
            if ignore is not None:
                blocked = repo.commit_refusal(old[0])
                if blocked:
                    raise Refusal(blocked)
                if repo.git('rev-parse', '--verify', 'HEAD')[1] != os.fsencode(plan['head']):
                    raise Refusal('HEAD changed since the preview; preview again')
                undo.append(('HEAD', verify_unchanged_head, (repo, plan['head'])))
                undo.append((quote(repo.ignore), restore_file, (repo.ignore, (ignore, old[0][1]), old[0])))
                replace(repo.ignore, old[0], ignore)
                repo.git('commit', '--only', '-m', COMMIT, '--', '.gitignore',
                         config=('core.hooksPath=/dev/null', 'commit.gpgSign=false', 'maintenance.auto=false', 'gc.auto=0'))
        print('Git: applied.')


def restore_config(repo, key, wanted, values):
    current = repo.config_values(key, local=True)
    if current == values:
        return
    if current != [wanted]:
        raise Refusal('a Git value changed during apply; use the backup')
    repo.git('config', '--local', '--unset-all', key)
    for value in values:
        repo.git('config', '--local', '--add', key, value)


def show(repo, only, preview):
    plan, _, _, _, _ = repo.plan(only)
    print(f'Git: {quote(repo.root)}')
    print(COPY)
    for key, (text, _) in plan['changes'].items():
        status = 'Change' if key in plan['chosen'] else 'Keep'
        print(f'{status} [{key}]: {text}')
    for note in plan['notes']:
        print(note)
    if not plan['chosen']:
        print('Git: no changes selected.')
    else:
        print('Backup: one private file under the plugin data root’s ' + STATE)
    if preview:
        print('Digest: ' + compact.digest(plan))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('report', 'preview', 'apply'))
    parser.add_argument('--only', action='append', default=[], metavar='CHANGE')
    parser.add_argument('--digest')
    parser.add_argument('--yes', action='store_true')
    args = parser.parse_args()
    try:
        repo = Repository(Path.cwd())
        if args.action == 'apply':
            apply(repo, args.only, args.digest, args.yes)
        else:
            if args.yes or args.digest is not None:
                raise Refusal('--yes and --digest are only for apply')
            show(repo, args.only, args.action == 'preview')
    except git_metadata.NoCheckout:
        print('Git unavailable: no Git repository')
        return 2
    except (Refusal, checks.Said) as error:
        print('Git unavailable: ' + str(error))
        return 2
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print('Git unavailable: inspection or apply failed (' + type(error).__name__ + ')')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
