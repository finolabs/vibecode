#!/usr/bin/env python3
"""Report, preview and apply the project Git settings. Previews stay in memory."""
import argparse
import base64
from contextlib import ExitStack, contextmanager
import fcntl
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import subprocess
import sys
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
MAX_PATHS = 4096
COPY = 'Paths, ignore lines and current Git config values shown here enter the host model’s context.'


class Refusal(ValueError):
    """A fixed refusal message or one containing only selected Git evidence."""


def quote(value):
    return json.dumps(os.fsdecode(value), ensure_ascii=True)


def array(raw):
    if not raw:
        return []
    if not raw.endswith(b'\0'):
        raise Refusal('invalid NUL-delimited Git output')
    values = raw[:-1].split(b'\0')
    if len(values) > MAX_PATHS * 4:
        raise Refusal('too many Git records to inspect')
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

    def git(self, *args, codes=(0,), input=None, config=(), cwd=None):
        result = checks.git_run(cwd or self.root, *args, input=input, config=config, timeout=self.remaining())
        if result.returncode not in codes or (args[0] in ('check-ignore', 'ls-files') and result.stderr):
            raise Refusal(f'git {args[0]} failed; review the repository and try again')
        if len(result.stdout) > checks.CAP * 8:
            raise Refusal(f'git {args[0]} output is too large')
        return result.returncode, result.stdout

    def tracked(self, patterns, *, others=False):
        kinds = ('--cached', '--others') if others else ('--cached',)
        return sorted(set(array(self.git('ls-files', '-z', *kinds, '--', *patterns)[1])))

    def ignored(self, paths):
        if not paths:
            return {}
        raw = b''.join(os.fsencode(path) + b'\0' for path in dict.fromkeys(paths))
        fields = array(self.git('check-ignore', '--no-index', '-v', '-z', '--stdin', input=raw, codes=(0, 1))[1])
        if len(fields) % 4:
            raise Refusal('invalid git check-ignore output')
        return {path: (source, number, pattern) for source, number, pattern, path in
                zip(fields[::4], fields[1::4], fields[2::4], fields[3::4]) if not pattern.startswith('!')}

    def paths(self):
        shared = [path for path in self.tracked(SHARED, others=True) if present(self.root / path)]
        tracked = self.tracked(MACHINE.values())
        paths = [path for path in self.tracked(MACHINE.values(), others=True) if present(self.root / path)]
        machine = {pattern: [path for path in paths if machine_matches(pattern, path)] for pattern in MACHINE}
        for pattern, matches in machine.items():
            if pattern.endswith('/') and (self.root / pattern).is_dir():
                matches.append(pattern)
        if len(shared) + sum(map(len, machine.values())) > MAX_PATHS:
            raise Refusal('too many shared or machine-local paths to inspect')
        return shared, tracked, machine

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

    def line_removals(self, shared, ignored, machine, raw):
        lines = file_lines(raw)
        by_line = {}
        for path in shared:
            source, number, _ = ignored.get(path, ('', '', ''))
            if source != '.gitignore':
                continue
            index = int(number) - 1
            if not 0 <= index < len(lines):
                raise Refusal('.gitignore changed during inspection; preview again')
            by_line.setdefault(index, []).append(path)
        if by_line:
            self.include_shadowed_lines(lines, by_line)
        result = {}
        for index, paths in sorted(by_line.items()):
            line = lines[index].rstrip(b'\r\n')
            matched = self.ignored_by_rules(lines[index], MACHINE.values())
            affected = sorted({path for path in machine if path.rstrip('/') in matched or
                               ignored.get(path, ('', '', ''))[:2] == ('.gitignore', str(index + 1))})
            result[index] = (line, paths, affected)
        return result

    def ignored_by_rules(self, rules, patterns):
        # Match root rules without using the live ignore files or writing a temporary file.
        excludes = ['--exclude=' + os.fsdecode(line.rstrip(b'\r\n')) for line in file_lines(rules)
                    if line.strip() and not line.startswith(b'#')]
        if not excludes:
            return set()
        return set(array(self.git('ls-files', '-z', '--cached', '--others', '--ignored',
                                  *excludes, '--', *patterns)[1]))

    def include_shadowed_lines(self, lines, by_line):
        # Removing the winning rule can expose another rule that hides the same file.
        shared = {path for paths in by_line.values() for path in paths}
        remaining = b''.join(line for index, line in enumerate(lines) if index not in by_line)
        hidden = self.ignored_by_rules(remaining, SHARED) & shared
        extra = []
        if not hidden:
            return
        for index, line in reversed(list(enumerate(lines))):
            if index in by_line or not line.strip() or line.startswith((b'#', b'!')):
                continue
            matched = self.ignored_by_rules(line, SHARED) & hidden
            if matched:
                by_line[index] = sorted(matched)
                extra.append(index)
        for index in reversed(extra):
            remaining = b''.join(line for n, line in enumerate(lines) if n not in by_line or n == index)
            if not self.ignored_by_rules(remaining, SHARED) & shared:
                del by_line[index]
        remaining = b''.join(line for index, line in enumerate(lines) if index not in by_line)
        if self.ignored_by_rules(remaining, SHARED) & shared:
            raise Refusal('overlapping .gitignore rules could not be resolved; review them before applying')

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
        shared, tracked, machine = self.paths()
        local_paths = sorted({path for paths in machine.values() for path in paths} | set(tracked))
        evidence = self.ignored([*shared, *local_paths])
        removals = self.line_removals(shared, evidence, local_paths, ignore[0])
        exclusion_lines = {os.fsdecode(line.rstrip(b'\r\n ')) for line in file_lines(exclude[0])}
        candidates = {}
        for pattern, paths in machine.items():
            forms = {pattern, '/' + pattern} if pattern.startswith('.claude/') else {pattern}
            if pattern == '.finolabs/':
                forms = checks.EXCLUDE_FORMS
            if (paths or pattern in CREATED) and not exclusion_lines & forms:
                candidates[f'exclude:{pattern}'] = pattern
        effective = self.config_snapshot()
        hook, stale, hook_note = self.hook_state(effective['core.hooksPath'])
        new_hook = None
        config = self.configuration(effective, include_local=True)
        changes = {}
        notes = []
        for key, (wanted, current, local) in config.items():
            observed = ', '.join(f'{quote(value)} from {quote(origin)}' for origin, value in current) or 'unset'
            item = f'config:{key}'
            if not current or current[-1][1] != wanted:
                changes[item] = (f'Set local {key} to {wanted} (current: {observed})', not current)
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
        for index, (line, paths, affected) in removals.items():
            text = (f'Remove .gitignore line {index + 1} {quote(line)}; '
                    f'hides {", ".join(map(quote, paths))}')
            if affected:
                text += f'; also hides machine-local {", ".join(map(quote, affected))}'
            if blocked:
                notes.append(f'{text}; unavailable: {blocked}')
            else:
                changes[f'ignore:{index + 1}'] = (text, True)
        if removals:
            notes.append(f'.gitignore removal is committed alone as {quote(COMMIT)}; setup never pushes.')
        for path in shared:
            if path in evidence and evidence[path][0] != '.gitignore':
                notes.append(hidden_line(path, evidence[path]) + '; review that ignore source')
        for path in tracked:
            notes.append(f'Machine-local path {quote(path)} is tracked; review the index in /setup project')
        unknown = set(only) - changes.keys()
        if unknown:
            if blocked and any(item.startswith('ignore:') for item in unknown):
                raise Refusal(blocked)
            raise Refusal('selected change is unavailable; report again')
        selected = tuple(key for key, (_, recommended) in changes.items() if key in only or (not only and recommended))
        selected_excludes = b''.join(os.fsencode(candidates[key]) + b'\n' for key in selected if key in candidates)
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
            'paths': [shared, tracked, machine], 'evidence': evidence, 'hooks_paths': effective['core.hooksPath'],
        }
        return version, selected_excludes, new_ignore, new_hook if 'hook' in selected else None, (ignore, exclude, hook)


def hidden_line(path, record):
    source, number, pattern = record
    return f'{quote(path)} is hidden by {quote(source)} line {number} {quote(pattern)}'


def doctor_paths(repo):
    shared, tracked, machine = repo.paths()
    actual = {path for paths in machine.values() for path in paths}
    evidence = repo.ignored([*shared, *sorted(actual)])
    hidden = [hidden_line(path, evidence[path]) for path in shared if path in evidence]
    local = [f'{quote(path)} is tracked' for path in tracked]
    local.extend(f'{quote(path)} is unhidden' for path in sorted(actual - evidence.keys()))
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
                 if not current or current[-1][1] != wanted]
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
        with ExitStack() as undo:
            for key, (wanted, current, previous) in plan['config'].items():
                if f'config:{key}' in plan['chosen']:
                    if (repo.config_values(key, local=True) != previous or
                            repo.config_values(key) != [value for pair in current for value in pair]):
                        raise Refusal('a Git value changed since the preview; preview again')
                    repo.git('config', '--local', '--replace-all', key, wanted)
                    undo.callback(restore_config, repo, key, wanted, previous)
                    if repo.config_values(key)[-1:] != [wanted]:
                        raise Refusal(f'a higher-precedence Git value still controls {key}; review its source')
            if excludes:
                updated = checks.add_exclude(repo.common, compact.content_hash(old[1][0]), excludes)
                undo.callback(replace, repo.exclude, updated, old[1][0])
            if hook is not None:
                replace(repo.hook, old[2], hook)
                undo.callback(replace, repo.hook, (hook, old[2][1]), old[2][0])
            if ignore is not None:
                blocked = repo.commit_refusal(old[0])
                if blocked:
                    raise Refusal(blocked)
                if repo.git('rev-parse', '--verify', 'HEAD')[1] != os.fsencode(plan['head']):
                    raise Refusal('HEAD changed since the preview; preview again')
                replace(repo.ignore, old[0], ignore)
                undo.callback(replace, repo.ignore, (ignore, old[0][1]), old[0][0])
                repo.git('commit', '--only', '-m', COMMIT, '--', '.gitignore',
                         config=('core.hooksPath=/dev/null', 'commit.gpgSign=false', 'maintenance.auto=false', 'gc.auto=0'))
            undo.pop_all()
        print('Git: applied.')


def restore_config(repo, key, wanted, values):
    if repo.config_values(key, local=True) != [wanted]:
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
