#!/usr/bin/env python3
"""Validated repository identity, project-scoped settings and read-only Git queries.

User scope is the data root; project scope is the same relative path (`PROJECT_FOLDERS`) inside the main checkout.
A linked worktree shares its main checkout's identity and folder only in the canonical, reciprocal, owner- and
mode-checked layout `<main>/.git/worktrees/<name>` that `git_metadata.git_dirs` requires. Two readers apply that
rule: `identity` (authorization: away permissions, their setup writer, branch and remote reads) reports a rejected
layout as unknown, and `layout` (display, capacity and checks) resolves it to the checkout's own root.
`settings.json` there counts only while its exact bytes match the SHA-256
approved in the private state folder, so a branch cannot raise `parallel` or redirect `tasks`. A file with no
approval record reads as unset; an approved file that is now missing, invalid, unsafe or changed is broken, which
capacity and ledger readers report as unknown (`settings_state`) and writers refuse to change. The approval of an
`autopilot` object also records the GitHub repository origin named when it was approved (`target`); a reader treats
a different origin as broken. Every approval record also carries the full SHA-256 of its main checkout root
(`identity`): the eight-character code only names the record's file, so a record bound to another checkout reads as
broken, and an `autopilot` object whose record carries no binding grants nothing (`bound`). Nothing is repaired on read;
`reset_settings` discards every setting to recover. The settings and identity readers run no Git subprocesses.
"""
from contextlib import contextmanager
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from typing import NamedTuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import git_metadata
import run_env

PROJECT_FOLDERS = ('.finolabs', 'vibecode')
SETTINGS_FILE = 'settings.json'
SETTINGS_LIMIT = 16384
SETTINGS_APPROVED = 'state/settings-approved'
RELEASE_FLOW_KEYS = ('release-branch', 'dev-build')
RELEASE_BASE = 'release-base'
RELEASE_SCALE = 'release-scale'
UNIT_REVIEW = 'unit-review'
BASE_SCALE_FIELDS = {
    'users-and-load': 'Users and load (now and expected)',
    'stage': 'Stage',
    'failure-cost': 'Cost of a failure',
    'simple-answer': 'Simple answer that is enough',
    'revisit-when': 'Revisit when',
}
REVIEW_STANCE_FIELDS = {
    'supported-environments': 'Supported environments',
    'threat-actors': 'Actors the product defends against',
    'accepted-risks': 'Risks the owner accepts',
}
SCALE_FIELDS = {**BASE_SCALE_FIELDS, **REVIEW_STANCE_FIELDS}
# The retired 'label' key is still valid in approved files written before 0.4.0.
SETTING_KEYS = ('ledger', 'tasks', 'parallel', 'parallel-caps', 'label', 'autopilot', 'auto-merge',
                'decision-matrix', 'deferred-tests', 'hosted-ci', RELEASE_BASE, RELEASE_SCALE, UNIT_REVIEW, *RELEASE_FLOW_KEYS)
# The release keys of docs/specs/review-scope.md I8, `on` or `off`, with the value an absent key means in an approved
# file (or with no file at all); an unreadable or unapproved file means `off` for both.
RELEASE_DEFAULTS = {'deferred-tests': 'on', 'hosted-ci': 'off'}
# The project-scoped away keys (docs/specs/autopilot.md "Project scope"), in stored order; every other autopilot
# key is user scope only, so a project file cannot carry it. Since 0.3.3 (docs/specs/afk-one-mode.md) only
# LIVE_AUTOPILOT_KEYS are written or read; the others stay valid in an approved file written before, so that file keeps
# its other settings, and nothing reads them.
AUTOPILOT_KEYS = {'mode': ('open', 'strict'), 'third-party-instructions': ('guard', 'open'),
                  'default-branch': ('guard', 'open'), 'task-choice': ('choose', 'listed'), 'push-and-pull-requests': ('yes', 'no'),
                  # `decide`: the decider may merge here under any lease when MERGE OK holds (docs/specs/afk-decider.md C)
                  'merge': ('yes', 'no', 'decide'), 'trusted-authors': ('own',), 'roots': None,
                  'max-runs': range(1, 10001), 'max-runtime-minutes': range(1, 1441),
                  'max-actions-per-hour': range(1, 10001),
                  'skill-repository': ('yes',), 'decide': None, 'non-production-targets': None,
                  'production-targets': None, 'test-commands': None, 'top-level-files': None,
                  'release-targets': None}
LIVE_AUTOPILOT_KEYS = ('third-party-instructions', 'default-branch')
# The commands a `release-targets` entry may start with: those `afk.py check` files under Tags and releases or Publishing.
RELEASE_FORMS = (('git', 'tag'), ('gh', 'release'), ('npm', 'publish'), ('pnpm', 'publish'))
# Categories a repository may let the agent decide (docs/specs/afk-per-project.md B); real users and customer data, and
# credentials, are never among them. `production` only here: the user scope never decides production.
DECIDE_KEYS = ('production', 'unrecoverable-deletion', 'messages-outside-the-repository', 'tags-and-releases',
               'publishing', 'shared-settings', 'recoverable-deletion', 'repository-comments')
# One exact deploy command: plain words joined by single spaces, no shell syntax.
TARGET_COMMAND = re.compile(r'[A-Za-z0-9@%+=:,./_-]+(?: [A-Za-z0-9@%+=:,./_-]+){0,31}')
MAX_TARGETS = 16
ROOT_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
METADATA_LIMIT = 4096
CODE = re.compile(r'[0-9a-f]{8}')
DIGEST = re.compile(r'[0-9a-f]{64}')
LABEL = re.compile(r'[A-Za-z0-9 ._-]{1,40}')
INSTRUCTION_FILES = ('CLAUDE.MD', 'CLAUDE.LOCAL.MD', 'AGENTS.MD', 'AGENTS.OVERRIDE.MD', 'GEMINI.MD',
                     'COPILOT-INSTRUCTIONS.MD', 'CONVENTIONS.MD', '.CURSORRULES', '.WINDSURFRULES', '.CLINERULES')
EXCLUDE_LINE = b'.finolabs/\n'
EXCLUDE_FORMS = {'.finolabs/', '.finolabs', '/.finolabs/', '/.finolabs', '.finolabs/*', '/.finolabs/*'}


@contextmanager
def open_dir(path):
    """Open every absolute component without following symlinks, including ancestors."""
    path = Path(os.path.abspath(path))
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _guarded(path, *, directory=False):
    """`git_metadata.opened`: walk from / with no-follow descriptors; every folder owned by root or this account and
    not group- or world-writable (a root-owned sticky ancestor excepted), the leaf owned by this account."""
    path = Path(os.path.abspath(path))
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for index, part in enumerate(path.parts[1:]):
            last = index == len(path.parts) - 2
            is_dir = not last or directory
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_DIRECTORY if is_dir else 0)
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            owners = {os.getuid()} if last else {0, os.getuid()}
            sticky = not last and info.st_uid == 0 and info.st_mode & stat.S_ISVTX
            if (info.st_uid not in owners or (info.st_mode & 0o022 and not sticky)
                    or not (stat.S_ISDIR(info.st_mode) if is_dir else stat.S_ISREG(info.st_mode))):
                raise ValueError('unsafe git metadata')
        yield fd
    finally:
        os.close(fd)


def _guarded_line(path):
    """One stripped line of a small metadata file opened through `_guarded`."""
    with _guarded(path) as fd:
        if os.fstat(fd).st_size > METADATA_LIMIT:
            raise ValueError('invalid repository metadata')
        data = os.read(fd, METADATA_LIMIT + 1)
    if len(data) > METADATA_LIMIT:
        raise ValueError('invalid repository metadata')
    return data.decode('utf-8').strip()


class Identity(NamedTuple):
    """A validated repository: its checkout root, main checkout root, own Git folder and common Git folder."""
    checkout: Path
    main: Path
    git: Path
    common: Path


def identity(cwd):
    """('found', Identity), ('absent', None) or ('unknown', None): the one repository identity authorization uses.

    `git_metadata.checkout_dirs` checks the working directory and every parent with no depth bound and accepts a
    linked worktree only in the canonical, reciprocal, owner- and mode-checked layout. Absent means every parent was
    checked and none holds `.git`. A rejected layout, an unreadable or unsafe folder, a `.git` link or a common folder
    not named `.git` is unknown, never the checkout's own identity.
    """
    try:
        checkout, git, common = git_metadata.checkout_dirs(cwd)
    except git_metadata.NoCheckout:
        return 'absent', None
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return 'unknown', None
    if common.name != '.git':
        return 'unknown', None
    return 'found', Identity(checkout, common.parent, git, common)


# The repository a GitHub mutation may name, read from the identity's own Git config as local metadata.
GITHUB = 'github.com'
OWNER_OR_NAME = re.compile(r'[A-Za-z0-9_.-]{1,100}')
TARGET = re.compile(r'github\.com/[a-z0-9_.-]{1,100}/[a-z0-9_.-]{1,100}')
SECTION = re.compile(r'\s*\[\s*([A-Za-z0-9-]+)(?:\s+"((?:[^"\\\n]|\\.)*)")?\s*\]\s*(?:[#;].*)?')
ENTRY = re.compile(r'\s*([A-Za-z][A-Za-z0-9-]*)\s*(?:=\s*(.*?))?\s*')
# Remote keys this reader understands; any other (mirror, receivepack, vcs, proxy...) is doubt.
REMOTE_KEYS = {'url', 'pushurl', 'fetch', 'gh-resolved', 'tagopt', 'prune', 'prunetags', 'push', 'skipdefaultupdate',
               'skipfetchall', 'followremotehead'}


def repository_target(host, owner, name):
    """`github.com/<owner>/<name>` casefolded for a GitHub repository, or None for anything else."""
    name = name.removesuffix('.git')
    if host.casefold() != GITHUB or not all(OWNER_OR_NAME.fullmatch(p) and p not in {'.', '..'} for p in (owner, name)):
        return None
    return '/'.join((GITHUB, owner.casefold(), name.casefold()))


def url_target(url):
    """The repository of a plain GitHub remote URL (https, ssh:// or scp form); None for any other form."""
    for pattern in (r'https://([A-Za-z0-9.-]+)/([^/]+)/([^/]+)', r'ssh://git@([A-Za-z0-9.-]+)/([^/]+)/([^/]+)',
                    r'git@([A-Za-z0-9.-]+):([^/]+)/([^/]+)'):
        match = re.fullmatch(pattern, url)
        if match:
            return repository_target(*match.groups())
    return None


def remote_config(ident):
    """{remote: {key: [value, ...]}} from the identity's own Git config; None on any doubt.

    Doubt: no config, a per-worktree config, an include, a URL rewrite (insteadOf, pushInsteadOf), a continuation
    line, a remote key outside `REMOTE_KEYS` or any line this small reader does not recognize. Global and system
    config are not read (an advisory limit in the spec). Raises on unsafe or unreadable metadata.
    """
    for folder in {ident.git, ident.common}:
        with git_metadata.opened(folder, directory=True) as fd:
            try:
                os.stat('config.worktree', dir_fd=fd, follow_symlinks=False)
                return None
            except FileNotFoundError:
                pass
    text = git_metadata.bounded(ident.common / 'config', 65536).decode('utf-8')
    found, section, subsection = {}, None, None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith(('#', ';')):
            continue
        if line.rstrip().endswith('\\'):
            return None
        header = SECTION.fullmatch(line)
        if header:
            section, subsection = header[1].casefold(), header[2]
            if section in {'include', 'includeif', 'url'}:
                return None
            if section == 'remote':
                if subsection is None:
                    return None
                found.setdefault(subsection, {})
            continue
        entry = ENTRY.fullmatch(line)
        if not entry or section is None:
            return None
        key = entry[1].casefold()
        if key in {'insteadof', 'pushinsteadof'}:
            return None
        if section == 'remote':
            if key not in REMOTE_KEYS:
                return None
            if key in {'url', 'pushurl'} and (not entry[2] or not re.fullmatch(r'[^\s"\\#;]+', entry[2])):
                return None
            found[subsection].setdefault(key, []).append(entry[2] or '')
    return found


def _origin(ident):
    try:
        config = remote_config(ident) if ident is not None else None
    except (OSError, ValueError, UnicodeError):
        return None
    return None if config is None else config.get('origin', {})


def origin_target(ident):
    """The GitHub repository of origin's single fetch URL, or None."""
    origin = _origin(ident)
    urls = (origin or {}).get('url', [])
    return url_target(urls[0]) if len(urls) == 1 else None


def push_target(ident):
    """The GitHub repository `git push origin` would update (its single pushurl, else its single url), or None."""
    origin = _origin(ident) or {}
    urls, destinations = origin.get('url', []), origin.get('pushurl', []) or origin.get('url', [])
    return url_target(destinations[0]) if len(urls) == 1 and len(destinations) == 1 else None


def layout(root):
    """(main checkout root, git common folder) of a repository root, the rules of `git_metadata.git_dirs`.

    A `.git` file counts as a linked worktree only in the canonical layout `<main>/.git/worktrees/<name>`: that
    folder lies outside this checkout, its `commondir` resolves to `<main>/.git`, and its `gitdir` points back to this
    checkout's `.git`. Every file and folder on the way is owner- and mode-checked. Anything else is the checkout's own
    root, so it cannot borrow another repository's identity, settings, checks or exclude file. Display, capacity and
    checks readers only: authorization uses `identity`, where a rejected layout is unknown.
    """
    root = Path(os.path.abspath(root))
    own = (root, root / '.git')
    try:
        line = _guarded_line(root / '.git')
        if not line.startswith('gitdir:'):
            return own
        gitdir = Path(os.path.abspath(root / line[len('gitdir:'):].strip()))
        common = gitdir.parent.parent
        if (gitdir.parent.name != 'worktrees' or common.name != '.git' or not gitdir.name
                or gitdir.is_relative_to(root)):
            return own
        relative = _guarded_line(gitdir / 'commondir')
        if not relative or Path(os.path.abspath(gitdir / relative)) != common:
            return own
        back = _guarded_line(gitdir / 'gitdir')
        if not back or Path(os.path.abspath(gitdir / back)) != root / '.git':
            return own
        with _guarded(gitdir, directory=True), _guarded(common, directory=True):
            pass
        return common.parent, common
    except (OSError, ValueError, UnicodeError):
        return own


def identity_digest(main):
    """The full SHA-256 of a main checkout root: what an approval record is bound to and checked against on read."""
    return hashlib.sha256(str(main).encode('utf-8')).hexdigest()


def code_of(main):
    """The eight-character display and file-name code of a main checkout root; it indexes, never authorizes."""
    return identity_digest(main)[:8]


def repository_code(root):
    """The 8-hex identity of a checkout: its main checkout root for a reciprocal linked worktree, else its own."""
    return code_of(layout(root)[0])


def git_query(root, *args):
    """(exit code, stdout) of a read-only Git query with a fixed prefix and allowlisted environment."""
    try:
        done = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-c', 'core.untrackedCache=false',
                               '-C', str(root), *args], capture_output=True, text=True, encoding='utf-8',
                              timeout=60, check=False, env=run_env.environment())
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return 1, ''
    return done.returncode, done.stdout


@contextmanager
def project_folder(main, create=False):
    """An fd of the project data folder under <main> opened with no-follow descent from the filesystem root; each folder owned by
    this account and not writable by others. Created folders are 0700. A link anywhere on the path is refused."""
    with open_dir(main) as top:
        fd = os.dup(top)
        try:
            for part in PROJECT_FOLDERS:
                if create:
                    try:
                        os.mkdir(part, 0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                os.close(fd)
                fd = child
                info = os.fstat(fd)
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                    raise ValueError('unsafe project folder')
            yield fd
        finally:
            os.close(fd)


def read_project_file(folder, name, limit):
    """A project file's bytes; FileNotFoundError when absent, ValueError when linked, unsafe or too large."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022
                or info.st_size > limit):
            raise ValueError('unsafe project file')
        data = os.read(fd, limit + 1)
        if len(data) > limit:
            raise ValueError('project file too large')
        return data
    finally:
        os.close(fd)


# Settings values, validated exactly as the host.md entries were

def valid_autopilot(value):
    """The closed `autopilot` object: at least one project-scoped key, each with a fixed value or a list."""
    if not isinstance(value, dict) or not value or not set(value) <= set(AUTOPILOT_KEYS):
        return False
    for key, item in value.items():
        if key == 'roots':
            if (not isinstance(item, list) or not 1 <= len(item) <= 16 or len(set(map(str, item))) != len(item)
                    or not all(isinstance(name, str) and ROOT_NAME.fullmatch(name)
                               and name.upper() not in INSTRUCTION_FILES for name in item)):
                return False
        elif key == 'decide':
            if (not isinstance(item, list) or len(set(map(str, item))) != len(item)
                    or not all(isinstance(name, str) and name in DECIDE_KEYS for name in item)):
                return False
        elif key == 'test-commands':
            # Exact test commands (docs/specs/afk-per-project.md F); git, gh and rm are classified by check itself.
            if (not isinstance(item, list) or not 1 <= len(item) <= MAX_TARGETS or len(set(map(str, item))) != len(item)
                    or not all(isinstance(c, str) and len(c) <= 240 and TARGET_COMMAND.fullmatch(c)
                               and c.split(' ')[0] not in {'git', 'gh', 'rm'} for c in item)):
                return False
        elif key == 'release-targets':
            # Exact tag, release and publish commands (docs/specs/afk-per-project.md G).
            if (not isinstance(item, list) or not 1 <= len(item) <= MAX_TARGETS or len(set(map(str, item))) != len(item)
                    or not all(isinstance(c, str) and len(c) <= 240 and TARGET_COMMAND.fullmatch(c)
                               and tuple(c.split(' ')[:2]) in RELEASE_FORMS for c in item)):
                return False
        elif key == 'top-level-files':
            # Exact top-level file names; a folder belongs in `roots`.
            if (not isinstance(item, list) or not 1 <= len(item) <= 16 or len(set(map(str, item))) != len(item)
                    or not all(isinstance(name, str) and ROOT_NAME.fullmatch(name)
                               and name.upper() not in INSTRUCTION_FILES for name in item)):
                return False
        elif key in ('non-production-targets', 'production-targets'):
            fewest = 1 if key == 'production-targets' else 0
            if (not isinstance(item, list) or not fewest <= len(item) <= MAX_TARGETS or len(set(map(str, item))) != len(item)
                    or not all(isinstance(c, str) and len(c) <= 240 and TARGET_COMMAND.fullmatch(c) for c in item)):
                return False
        elif isinstance(AUTOPILOT_KEYS[key], range):
            if type(item) is not int or item not in AUTOPILOT_KEYS[key]:
                return False
        elif not isinstance(item, str) or item not in AUTOPILOT_KEYS[key]:
            return False
    return True


def autopilot_value(text):
    """The canonical `autopilot` object of a JSON string to write (fixed key order); ValueError when it is not valid
    or names a key that is no longer written (`mode`, the limits and the other keys only `strict` read)."""
    if not isinstance(text, str) or len(text) > 4096:
        raise ValueError('invalid project setting')
    value = json.loads(text, object_pairs_hook=_object, parse_constant=_constant)
    if not valid_autopilot(value) or not set(value) <= set(LIVE_AUTOPILOT_KEYS):
        raise ValueError('invalid project setting')
    return {key: value[key] for key in AUTOPILOT_KEYS if key in value}


def decision_matrix_value(text):
    """The `decision-matrix` override object of a JSON string to write; ValueError when it is not one JSON object.
    Its rows are checked by the resolver against each user's own matrix (docs/specs/decision-matrix.md part E2a)."""
    if not isinstance(text, str) or len(text) > SETTINGS_LIMIT // 2:
        raise ValueError('invalid project setting')
    value = json.loads(text, object_pairs_hook=_object, parse_constant=_constant)
    if not isinstance(value, dict):
        raise ValueError('invalid project setting')
    return value


def release_scale_value(text):
    if not isinstance(text, str) or len(text) > SETTINGS_LIMIT:
        raise ValueError('invalid project setting')
    try:
        scale = json.loads(text, object_pairs_hook=_object, parse_constant=_constant)
    except (ValueError, RecursionError):
        raise ValueError('invalid project setting') from None
    if not valid_setting(RELEASE_SCALE, scale):
        raise ValueError('invalid project setting')
    return scale


def valid_setting(key, value):
    if key == 'autopilot':
        return valid_autopilot(value)
    if key == 'decision-matrix':
        # Any object: the resolver checks it against each user's own matrix and ignores a refused one, so a
        # bad override never makes the other settings unknown (docs/specs/decision-matrix.md part E2a).
        return isinstance(value, dict)
    if key == RELEASE_SCALE:
        if (not isinstance(value, dict) or value.keys() not in (BASE_SCALE_FIELDS.keys(), SCALE_FIELDS.keys())
                or not all(isinstance(line, str) and 0 < len(line) <= 200 and line == line.strip()
                           and line.isprintable() for line in value.values())):
            return False
        # Accept counts as bands, e.g. "under 100 users" or "100 to 200 orders per hour".
        number = r'\b[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?\b'
        band = rf'\b(?:under|over|at least|up to) {number}|{number} to {number}'
        return (value['stage'] in ('trial', 'internal use', 'public', 'critical')
                and value['failure-cost'] in ('cheap to undo', 'costs money or time', 'loses data or trust')
                and re.search(r'\d', re.sub(band, '', value['users-and-load'], flags=re.IGNORECASE)) is None)
    if not isinstance(value, str):
        return False
    if key == 'parallel':
        return bool(re.fullmatch(r'[0-9]{1,2}', value) and 1 <= int(value) <= 32)
    if key == 'parallel-caps':
        seen = set()
        for item in value.split(','):
            match = re.fullmatch(r'(claude|codex|antigravity)=([0-9]{1,2})', item.strip())
            if not match or not 1 <= int(match[2]) <= 32 or match[1] in seen:
                return False
            seen.add(match[1])
        return True
    if key == 'auto-merge':
        return value in ('on', 'off')  # docs/specs/auto-merge.md
    if key == UNIT_REVIEW:
        return value in ('light', 'full')
    if key in RELEASE_DEFAULTS or key in RELEASE_FLOW_KEYS:
        return value in ('on', 'off')
    if key == RELEASE_BASE:
        prefix = 'refs/remotes/origin/'
        branch = value.removeprefix(prefix)
        return (value.startswith(prefix) and bool(re.fullmatch(r'[A-Za-z0-9_./-]{1,200}', branch))
                and '..' not in branch and not branch.endswith('.')
                and all(part and not part.startswith('.') and not part.endswith('.lock')
                        for part in branch.split('/')))
    if key in ('ledger', 'label'):
        return bool(LABEL.fullmatch(value) and value.strip())
    if key == 'tasks':
        return bool(re.fullmatch(r'[A-Za-z0-9._/-]{1,120}', value) and value.endswith('.md')
                    and all(part not in ('', '.', '..') for part in value.split('/'))
                    and value.split('/')[:2] != ['specs', 'archive']
                    and value.split('/')[-1].upper() not in INSTRUCTION_FILES)
    return False


def _object(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError('duplicate key')
    return dict(pairs)


def _constant(value):
    raise ValueError('constant')


def parse_settings(raw):
    """The settings of the closed schema `{"version": 1, <key>: "<value>", ..., "autopilot": {...},
    "decision-matrix": {...}, "release-scale": {...}}`; anything else raises."""
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=_object, parse_constant=_constant)
    if (not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] != 1
            or not set(data) - {'version'} <= set(SETTING_KEYS)):
        raise ValueError('invalid settings file')
    values = {key: value for key, value in data.items() if key != 'version'}
    for key, value in values.items():
        if not valid_setting(key, value):
            raise ValueError('invalid settings file')
    return values


def render_settings(values):
    """The exact bytes a writer stores: the version, then every set key in fixed order."""
    data = {'version': 1}
    for key in SETTING_KEYS:
        if key == 'autopilot' and key in values and isinstance(values[key], dict):
            data[key] = {name: values[key][name] for name in AUTOPILOT_KEYS if name in values[key]}
        elif key == RELEASE_SCALE and key in values and valid_setting(key, values[key]):
            data[key] = {name: values[key][name] for name in SCALE_FIELDS if name in values[key]}
        elif key in values:
            data[key] = values[key]
    raw = (json.dumps(data, indent=2, ensure_ascii=True) + '\n').encode()
    parse_settings(raw)
    return raw


def read_record(code):
    """The approval record filed under a code, `{sha256, approved[, target][, identity]}`; FileNotFoundError when
    none, ValueError when invalid. `target` is the GitHub repository (`github.com/<owner>/<name>`, or null) its
    `autopilot` object and `auto-merge` key are bound to; `identity` is the `identity_digest` of the main checkout it was approved for,
    absent only in a record written before that binding."""
    if not isinstance(code, str) or not CODE.fullmatch(code):
        raise ValueError('invalid code')
    with dr.data_folder(SETTINGS_APPROVED, private=True) as folder:
        record = json.loads(dr.read_file(folder, code + '.json', 4096), object_pairs_hook=_object)
    if (not isinstance(record, dict) or set(record) - {'target', 'identity'} != {'sha256', 'approved'}
            or not isinstance(record['sha256'], str) or not DIGEST.fullmatch(record['sha256'])
            or 'identity' in record and not (isinstance(record['identity'], str)
                                             and DIGEST.fullmatch(record['identity']))
            or type(record['approved']) is not int or record['approved'] < 0
            or record.get('target') is not None and not (isinstance(record['target'], str)
                                                         and TARGET.fullmatch(record['target']))):
        raise ValueError('invalid approval')
    return record


def read_approved(code):
    """The approved SHA-256 of this repository's settings file; FileNotFoundError when none, ValueError when invalid."""
    return read_record(code)['sha256']


class SettingsNeedSetup(ValueError):
    """An approved settings file is now missing, unreadable, unsafe, malformed or changed: limits are unknown."""


def _read_state(main):
    """(state, values, approved digest or None, approval record or None) of the settings under one main root."""
    try:
        record = read_record(code_of(main))
    except FileNotFoundError:
        return 'unset', {}, None, None
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return 'broken', {}, None, None
    if record.get('identity', identity_digest(main)) != identity_digest(main):
        return 'broken', {}, None, None  # another checkout's record filed under a colliding code
    try:
        with project_folder(main) as folder:
            raw = read_project_file(folder, SETTINGS_FILE, SETTINGS_LIMIT)
        digest = hashlib.sha256(raw).hexdigest()
        if record['sha256'] != digest:
            return 'broken', {}, None, None
        return 'approved', parse_settings(raw), digest, record
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return 'broken', {}, None, None


def settings_state(root):
    """('unset', {}), ('approved', values) or ('broken', {}) for this repository's settings file.

    Unset means no approval record: never configured, or a file nobody approved here (a branch-supplied file sets
    nothing). Broken means an approval record exists but the file is missing, unreadable, unsafe, malformed or its
    digest differs, or the record itself cannot be read; callers then report unknown instead of the defaults.
    `root` None means no repository, which is unset. Resolved through `layout`, so never used for authorization.
    """
    if root is None:
        return 'unset', {}
    try:
        main, _ = layout(root)
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return 'broken', {}
    return _read_state(main)[:2]


def autopilot_binding(ident):
    """(state, values, approved digest, approval record) of a validated identity's settings, for authorization."""
    return _read_state(ident.main)


def bound(record, ident):
    """True when an approval record carries this validated identity's full main checkout digest; an `autopilot`
    object grants nothing without it."""
    return isinstance(record, dict) and record.get('identity') == identity_digest(ident.main)


def preview_token(ident, state, prior, target, value):
    """The SHA-256 a setup preview shows and its apply must repeat: identity, prior state and digest, the origin the
    approval would bind and the desired `autopilot` object (None to remove it)."""
    payload = [str(ident.checkout), str(ident.main), state, prior, target, value]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def read_settings(root):
    """This repository's approved settings as a dict of set keys; unset and broken are both empty here, so task-file
    readers fall back to off and none. Capacity and ledger readers use `settings_state` to tell them apart."""
    return settings_state(root)[1]


def release_project_settings(root):
    """Distinguish no project file from one that cannot be trusted for release settings."""
    if root is None:
        return 'unreadable', {}
    state, values = settings_state(root)
    if state == 'approved':
        return 'repository', values
    if state != 'unset':
        return 'unreadable', {}
    try:
        main, _ = layout(root)
        with project_folder(main) as folder:
            os.stat(SETTINGS_FILE, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return 'default', {}
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return 'unreadable', {}
    return 'unapproved', {}


def read_release_scale(root, *, stored=None):
    """The approved release scale with any stance fields, or None when unusable."""
    source, values = release_project_settings(root) if stored is None else stored
    scale = values.get(RELEASE_SCALE)
    return scale if source == 'repository' and valid_setting(RELEASE_SCALE, scale) else None


def release_settings(root, *, stored=None):
    """The effective release keys (docs/specs/review-scope.md I8) as {key: (value, source)}.

    `repository`: the approved file sets the key. `default`: an approved file without the key, or no settings file
    and no approval record at all (`deferred-tests` on, `hosted-ci` off). `unapproved`: a settings file nobody approved
    here (a branch-supplied file or a hand edit). `unreadable`: broken settings, an unsafe folder or no repository.
    Both of the last two read as `off`, so a failure lands on per-task tests and the local runner. Never authorizes.
    """
    source, values = release_project_settings(root) if stored is None else stored
    if source in ('unreadable', 'unapproved'):
        return {key: ('off', source) for key in RELEASE_DEFAULTS}
    return {key: (values[key], 'repository') if key in values else (default, 'default')
            for key, default in RELEASE_DEFAULTS.items()}


def _write_approval(folder, code, raw, binding):
    record = {'sha256': hashlib.sha256(raw).hexdigest(), 'approved': int(time.time()), **binding}
    dr.atomic_write(folder, code + '.json', json.dumps(record, sort_keys=True).encode())


def _remove(name, folder):
    try:
        os.unlink(name, dir_fd=folder)
        os.fsync(folder)
    except FileNotFoundError:
        pass


def write_setting(root, key, value, ident=None, expect=None):
    """Set (or clear, with None) one key in this repository's settings file and approve the new bytes.

    Starts from the full settings state: unset starts empty (an unapproved file's values are never carried forward),
    approved starts from the approved values, and broken raises `SettingsNeedSetup` with nothing written, so a
    partial update never drops the keys the broken file held; `reset_settings` is the recovery. Returns False when
    nothing changed. Never opens host.md.

    The `autopilot` object is written only for a validated `ident` (never the `layout` fallback); its approval binds
    the origin read now, and `expect`, when given, must equal the `preview_token` of the state found under the lock,
    so a concurrent change or a new origin refuses the write. Setting `auto-merge` also needs a validated `ident` and
    binds the GitHub repository origin both fetches from and pushes to. A binding that would move while the other of
    those two keys is set refuses. Other keys carry the recorded binding forward unchanged.
    The settings file is written before its approval, so an interrupted pair reads as broken.
    """
    if key == 'label' or key not in SETTING_KEYS or value is not None and not valid_setting(key, value):
        raise ValueError('invalid project setting')
    if key == 'autopilot' and not isinstance(ident, Identity):
        raise ValueError('away settings need a validated repository identity')
    if key == 'auto-merge' and not isinstance(ident, Identity):
        raise ValueError('auto-merge needs a validated repository identity')
    main = ident.main if isinstance(ident, Identity) else layout(root)[0]
    code = code_of(main)
    with dr.data_folder(SETTINGS_APPROVED, create=True, private=True) as approvals:
        fcntl.flock(approvals, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state, values, prior, record = _read_state(main)
        if state not in ('unset', 'approved'):
            raise SettingsNeedSetup('project settings need setup again')
        if key == 'autopilot':
            target = origin_target(ident)
            if expect is not None and expect != preview_token(ident, state, prior, target, value):
                raise ValueError('the shown preview is stale')
            binding = {'target': target}
            same = (record or {}).get('target', ...) == target and bound(record, ident) or 'autopilot' not in values
        elif key == 'auto-merge' and value is not None:
            # The grant binds the one GitHub repository origin fetches from and pushes to (docs/specs/auto-merge.md).
            target = origin_target(ident)
            if target is None or push_target(ident) != target:
                raise ValueError('auto-merge needs an origin that fetches from and pushes to one GitHub repository')
            binding = {'target': target}
            same = (record or {}).get('target', ...) == target and bound(record, ident)
        else:
            binding = {'target': record['target']} if record and 'target' in record else {}
            same = True
        binding['identity'] = identity_digest(main)
        # A new binding never carries the other bound key's grant to another repository.
        kept = [k for k in ('autopilot', 'auto-merge') if k != key and k in values]
        if kept and binding.get('target') != (record or {}).get('target'):
            raise ValueError('the origin changed: clear %s before this setting' % kept[0])
        values = dict(values)
        if values.get(key) == value and same:
            return False
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value
        raw = render_settings(values)
        with project_folder(main, create=True) as folder:
            if values:
                dr.atomic_write(folder, SETTINGS_FILE, raw)
                _write_approval(approvals, code, raw, binding)
            else:
                _remove(SETTINGS_FILE, folder)
                _remove(code + '.json', approvals)
    return True


def reset_settings(root):
    """Discard every project setting of this repository: remove its settings file, then its approval record, under
    the setters' lock, so the repository reads as never configured. The one recovery from broken settings.

    A project folder that is a link or unsafe refuses with the record kept, so the state stays broken, never unset.
    """
    main, _ = layout(root)
    code = code_of(main)
    with dr.data_folder(SETTINGS_APPROVED, create=True, private=True) as approvals:
        fcntl.flock(approvals, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with project_folder(main) as folder:
                _remove(SETTINGS_FILE, folder)
        except FileNotFoundError:
            pass
        _remove(code + '.json', approvals)


def ensure_excluded(root):
    """Add `.finolabs/` to `<main>/.git/info/exclude` of the validated layout when missing, never to a tracked
    .gitignore and never under any other folder.

    True when the line is present afterwards; False when it could not be added (a link, an unsafe file, no folder).
    """
    try:
        main, common = layout(root)
        if common != main / '.git':
            return False
        with _guarded(common, directory=True) as git:
            try:
                os.mkdir('info', 0o755, dir_fd=git)
            except FileExistsError:
                pass
            info = os.open('info', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=git)
            try:
                if os.fstat(info).st_uid != os.getuid() or os.fstat(info).st_mode & 0o022:
                    return False
                try:
                    raw = dr.read_file(info, 'exclude', 262144)
                    mode = stat.S_IMODE(os.stat('exclude', dir_fd=info, follow_symlinks=False).st_mode)
                except FileNotFoundError:
                    raw, mode = b'', 0o644
                lines = {line.strip() for line in raw.decode('utf-8', 'replace').splitlines()}
                if lines & EXCLUDE_FORMS:
                    return True
                if raw and not raw.endswith(b'\n'):
                    raw += b'\n'
                temporary = '.write-' + os.urandom(12).hex()
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=info)
                try:
                    with os.fdopen(fd, 'wb') as stream:
                        os.fchmod(stream.fileno(), mode)
                        stream.write(raw + EXCLUDE_LINE)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(temporary, 'exclude', src_dir_fd=info, dst_dir_fd=info)
                    os.fsync(info)
                finally:
                    try:
                        os.unlink(temporary, dir_fd=info)
                    except FileNotFoundError:
                        pass
                return True
            finally:
                os.close(info)
    except (OSError, ValueError, UnicodeError):
        return False
