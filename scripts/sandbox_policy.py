"""The opt-in shared sandbox of delegated runs (docs/specs/shared-sandbox.md, the fourteenth scoped exception).

Reads `## Sandbox` in canonical host.md, builds one `srt` policy per run from it and the run's checkout (never from a
repository file), checks the recorded `srt`, and returns the launch prefix. While it is on, a covered run starts inside
it or not at all. Importing this module does nothing.
"""
import datetime
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time

import data_root as dr
import git_metadata
import load_guard_config
import run_env

SECTION = '## Sandbox'
UNAVAILABLE = ("delegate_env: refused: the shared sandbox is on but could not be applied; the user can fix it or set "
               "FNL_SHARED_SANDBOX=off to use each host's own sandbox")
# Linux joins when a recorded run proves the policy there: `srt` expands a `**` deny once, at launch, so a project
# settings folder created later in a nested folder would stay writable.
PLATFORMS = ('darwin',)
STATE = 'state/sandbox'
POLICY = re.compile(r'policy-[0-9a-f]{16}\.json')
PROBE_SECONDS = 30
SETTINGS_LIMIT = 262144
# `srt` puts the first 100 characters of the command it runs into the system log's violation entries and its proxy's
# user name. This constant fills them, so no part of a brief does.
MARK = ['/usr/bin/env', 'FNL_SHARED_SANDBOX_RUN=' + '-' * 100]

HOST = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]')
# Pushing stays with the coordinator (spec decision B7): never allowed, even when the user lists it. The other two
# names reach the same Git service.
PUSH_HOSTS = {'github.com', 'www.github.com', 'ssh.github.com'}
API_HOST = 'api.github.com'
# Provisional until each family's debug run is recorded (spec E4).
PROVIDER_HOSTS = {
    'claude': ('api.anthropic.com',),
    'codex': ('api.openai.com', 'chatgpt.com', 'auth.openai.com'),
    'antigravity': ('cloudcode-pa.googleapis.com', 'oauth2.googleapis.com', 'accounts.google.com'),
}
# Session, log and cache folders inside the family's config folder; provisional like the hosts. Folders whose files
# another session would execute (shell snapshots, session environments, codex's tmp) are left out on purpose.
WRITABLE = {
    'claude': ('projects', 'sessions', 'debug', 'logs', 'cache'),
    'codex': ('sessions', 'archived_sessions', 'log', 'cache'),
    'antigravity': tuple('antigravity-cli/' + name for name in ('conversations', 'brain', 'log', 'cache')),
}
# Settings, hooks, plugins, skills and instructions stay denied even when a folder the user listed covers them.
# The login files stay denied the same way. `srt` reads `*` in a deny as a pattern; claude's project memory is loaded
# as instructions by later sessions.
WRITE_DENIED = {
    'claude': ('.claude.json', '.credentials.json',
               'settings.json', 'settings.local.json', 'CLAUDE.md', 'hooks', 'plugins', 'skills', 'commands',
               'agents', 'rules', 'projects/*/memory'),
    'codex': ('auth.json', 'config.toml', 'hooks.json', 'AGENTS.md', 'hooks', 'plugins', 'skills', 'prompts', 'agents', 'rules',
              'cache/remote_plugin_catalog', 'cache/bundled_plugin_exclusions'),
    'antigravity': ('oauth_creds.json', 'google_accounts.json', 'settings.json', 'GEMINI.md', 'config', 'hooks', 'plugins', 'skills', 'agents',
                    *('antigravity-cli/' + name for name in ('settings.json', 'mcp_config.json', 'hooks', 'plugins',
                                                             'plugin_data', 'skills', 'bin', 'builtin',
                                                             'cache/marketplaces'))),
}
# Project settings anywhere in the run's worktree: permissions, hooks and servers a later session there would load, some of
# them ignored by git and so absent from the diff the coordinator reads.
PROJECT_DENIED = ('.claude', '.codex', '.gemini', '.agents', '.antigravity', '.mcp.json')
DEFAULT_FOLDER = {'claude': '.claude', 'codex': '.codex', 'antigravity': '.gemini'}
AGENT_FOLDERS = ('.claude', '.codex', '.gemini', '.antigravity', '.zcode')  # with every name they start
READ_DENIED = (
    '.ssh', '.aws', '.gnupg',
    'Library/Application Support/Google/Chrome', 'Library/Application Support/Chromium',
    'Library/Application Support/BraveSoftware', 'Library/Application Support/Microsoft Edge',
    'Library/Application Support/Firefox', 'Library/Application Support/Arc', 'Library/Application Support/Vivaldi',
    'Library/Application Support/com.operasoftware.Opera', 'Library/Safari', 'Library/Cookies',
    'Library/Containers/com.apple.Safari',
    '.mozilla', '.config/google-chrome', '.config/chromium', '.config/BraveSoftware', '.config/microsoft-edge',
    '.config/vivaldi', '.config/opera',
)

BYPASS = {'--dangerously-bypass-approvals-and-sandbox', '--yolo'}
SHELLS = {'sh', 'bash', 'zsh', 'dash', 'ksh', 'fish'}


class Unavailable(ValueError):
    """The shared sandbox is on and covers this run, but could not be applied."""


def switched_off():
    return os.environ.get('FNL_SHARED_SANDBOX', '').lower() == 'off'


def folders(value):
    """Literal absolute folders only: no pattern, no relative part, no control character."""
    result = value.split(', ')
    for folder in result:
        path = Path(folder)
        if not path.is_absolute() or '..' in path.parts or str(path) != folder:
            raise ValueError('refused folder')
        literal(folder)
    return result


def literal(path):
    """`srt` reads these characters as a pattern, so a path that holds one could widen the policy."""
    if re.search(r'[*?\[\]\x00-\x1f\x7f]', str(path)):
        raise ValueError('refused path')
    return path


def reading(text):
    """The `## Sandbox` settings as a dict when on, else None; a malformed section is off."""
    try:
        _, entries = load_guard_config.heavy_jobs(text, SECTION)
        values = {}
        for line in entries.values():
            if not line.strip():
                continue
            match = re.fullmatch(r'- (Shared sandbox|srt|Network|Extra writable|Extra read-denied): (.+)', line)
            if not match or match[1] in values:
                raise ValueError('invalid sandbox section')
            values[match[1]] = match[2]
        state = re.fullmatch(r'on(?: \((\d{4}-\d{2}-\d{2})\))?', values.get('Shared sandbox', ''))
        program = re.fullmatch(r'(/.+), version (\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?)', values.get('srt', ''))
        if not state or not program:
            return None
        if state[1]:
            datetime.date.fromisoformat(state[1])
        hosts = values.get('Network', API_HOST).split(', ')
        if not all(HOST.fullmatch(host) for host in hosts):
            raise ValueError('refused host')
        [srt] = folders(program[1])
        return {'srt': Path(srt), 'version': program[2], 'hosts': hosts,
                'writable': folders(values['Extra writable']) if 'Extra writable' in values else [],
                'read_denied': folders(values['Extra read-denied']) if 'Extra read-denied' in values else []}
    except ValueError:
        return None


def configuration():
    if switched_off():
        return None
    try:
        return reading(dr.read_data('host.md', load_guard_config.LIMIT).decode())
    except (OSError, ValueError):
        return None


def agent_command(argv):
    """The agent's own command line, its name first, behind the documented launch wrappers (a hard cap by `timeout` or
    Perl, caffeinate, a zsh function), up to its own `--`, since what follows is text; empty when there is none to
    see."""
    rest = list(argv)
    while rest:
        name = Path(rest[0]).name
        if name == 'perl' and rest[1:2] == ['-e']:
            rest = rest[3:]
        elif name in ('caffeinate', 'timeout', 'gtimeout'):
            valued = ('-t', '-w') if name == 'caffeinate' else ('-k', '-s', '--kill-after', '--signal')
            rest = rest[1:]
            while rest and rest[0].startswith('-'):
                rest = rest[2 if rest[0] in valued else 1:]
            if name != 'caffeinate':
                rest = rest[1:]  # the duration
        elif name == 'zsh' and rest[1:2] == ['-ic'] and len(rest) > 2:
            match = re.fullmatch(r'([A-Za-z0-9_-]+) "\$@"', rest[2])
            return until_text([match[1], *rest[4:]]) if match else []
        else:
            return until_text(rest)
    return []


def until_text(command):
    return command[:command.index('--')] if '--' in command else command


def program_name(argv):
    return next((Path(item).name for item in agent_command(argv)[:1]), None)


def runner_files(command):
    """The program and, when Node starts it, the script after it."""
    return command[:2] if command[:1] and Path(command[0]).name == 'node' else command[:1]


def installed_agybird(files):
    """Whether these are an installed agybird's own runner and the Node that starts it. A file in a git work tree could
    have been written by an earlier run, and nothing confines the desktop transport."""
    found = [shutil.which(files[0]), *files[1:]]
    return (Path(files[-1]).with_name('agybird.mjs').is_file()
            and all(path and os.path.isabs(path) and not in_repository(path)
                    and not in_repository(os.path.realpath(path)) for path in found))


def values(argv, *names):
    """Every value the command line gives an option, in both spellings."""
    found = []
    for index, item in enumerate(argv):
        if item in names:
            found.append(argv[index + 1] if index + 1 < len(argv) else '')
        found += [item[len(name) + 1:] for name in names if name.startswith('--') and item.startswith(name + '=')]
    return found


def covers(family, argv):
    """Claude Code, Codex and the Antigravity CLI. The Antigravity desktop transport is never wrapped. Of agybird's
    runners, `agybird.mjs` is the CLI's, `desktop.mjs` the desktop's, and `companion.mjs` must say which it uses: its
    own default could be either."""
    if family != 'antigravity':
        return family in PROVIDER_HOSTS
    command = agent_command(argv)
    files = runner_files(command)
    name = Path(files[-1]).name if files else None
    via = set(values(command, '--via'))
    if program_name(argv) == 'agy' or via == {'cli'} or (name == 'agybird.mjs' and not via):
        return True
    desktop = (name == 'companion.mjs' and via == {'desktop'}) or (name == 'desktop.mjs' and not via)
    if desktop and installed_agybird(files):
        return False
    raise ValueError('unknown transport')


def settings_bypass(value):
    """True when a Claude Code `--settings` value (inline JSON or a file) sets its Bash sandbox to anything but `true`,
    or cannot be read in full here, since the child might still read it."""
    try:
        if not value.lstrip().startswith('{'):
            with open(os.open(value, os.O_RDONLY | os.O_NONBLOCK), 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > SETTINGS_LIMIT:
                    raise ValueError('refused settings')
                value = stream.read().decode()
        return json.loads(value).get('sandbox', {}).get('enabled', True) is not True
    except (OSError, ValueError, AttributeError, RecursionError):
        return True


def bypasses(family, argv):
    """True when an argument turns a host's own sandbox off, which is allowed only inside the shared sandbox."""
    for index, item in enumerate(argv):
        if item in BYPASS:
            return True
        if Path(item).name in SHELLS and re.fullmatch(r'-[A-Za-z]*c', ''.join(argv[index + 1:index + 2])) \
                and any(flag in text for text in argv[index + 2:index + 3] for flag in BYPASS):
            return True
    if family != 'claude':
        return False
    if (program_name(argv) or '').startswith('claude'):
        argv = agent_command(argv)  # the brief after its `--` is not an option
    return any(map(settings_bypass, values(argv, '--settings')))


def config_folder(family, argv, env, home):
    """The config folder this run uses: the explicit one, the default install's, or the one the quota config records
    for a `claude<suffix>` or `codex<suffix>` command. An unknown command has no folder, so the run is refused."""
    default = home / DEFAULT_FOLDER[family]
    name = program_name(argv)
    if family == 'antigravity':
        return default
    explicit = env.get({'claude': 'CLAUDE_CONFIG_DIR', 'codex': 'CODEX_HOME'}[family])
    if name == family:
        folder = Path(explicit) if explicit else default
    elif name and name.startswith(family):
        import quota_probe
        recorded = quota_probe.canonical_config(inventory=True).get(family, {}).get('configs', {})
        labels = [name[len(family):], *([name] if family == 'claude' else [])]
        found = {recorded[label] for label in labels if label != 'default' and recorded.get(label)}
        if len(found) != 1:
            raise ValueError('unknown install')
        folder = Path(found.pop())
    else:
        raise ValueError('unknown command')
    run_env.checked_config_dir(folder)
    return folder


def checkout(argv):
    """(worktree, git folder, common folder) of the working folder; a run pointed at another checkout is refused."""
    found = git_metadata.checkout_dirs(os.getcwd())
    for index, item in enumerate(argv):
        target = None
        if item in ('-C', '--cd', '--cwd') and index + 1 < len(argv):
            target = argv[index + 1]
        elif item.startswith(('--cd=', '--cwd=')):
            target = item.split('=', 1)[1]
        if target is not None and git_metadata.checkout_dirs(target)[0] != found[0]:
            raise ValueError('another checkout')
    return found


def inside(path, folder):
    """Whether `path` is `folder` or lies under it, by file identity where it exists (case-insensitive disks)."""
    path, folder = Path(path), Path(folder)
    if folder in (path, *path.parents):
        return True
    try:
        target = os.stat(folder)
    except FileNotFoundError:
        return False
    for item in (path, *path.parents):
        try:
            if os.path.samestat(os.stat(item), target):
                return True
        except FileNotFoundError:
            continue
    return False


def policy(family, config, settings, home, root, found, temporary):
    """The `srt` settings for one run: paths and host names only."""
    worktree, git, common = found
    caches = home / ('Library/Caches' if sys.platform == 'darwin' else '.cache')
    write = [worktree, common, root / 'logs', root / 'state/review-posting', dr.default_root() / 'heavy.lock',
             temporary, *(config / name for name in WRITABLE[family]),
             *([caches / 'claude-cli-nodejs'] if family == 'claude' else []), *map(Path, settings['writable'])]
    for path in write:
        # A writable folder replaced by a link in an earlier run would move the write access somewhere else.
        if os.path.realpath(literal(path)) != str(path):
            raise ValueError('refused writable path')
    own = {root / 'logs', root / 'state/review-posting', dr.default_root() / 'heavy.lock'}
    for path in write:
        # The default folder holds the pointer to a moved data root, so it is protected beside the root in use.
        if inside(home, path) or path not in own and any(inside(folder, path) or inside(path, folder)
                                                         for folder in (root, dr.default_root())):
            raise ValueError('writable path too wide')
    # What the coordinator's later git commands would trust or run. `worktrees/*` covers every linked worktree on
    # macOS; the run's own files are also named, since Linux expands a pattern only over files that exist.
    deny = [common / name for name in ('hooks', 'config', 'config.worktree', 'modules', 'commondir', 'gitdir')]
    deny += [folder / name for folder in dict.fromkeys((common / 'worktrees/*', *([git] if git != common else [])))
             for name in ('config.worktree', 'commondir', 'gitdir')]
    if git != common:
        deny.append(worktree / '.git')
    deny += [worktree / prefix / name for name in PROJECT_DENIED for prefix in ('', '**')]
    deny += [config / name for name in WRITE_DENIED[family]]
    # `srt` makes these writable for every command; the rule does not.
    shared = Path(os.path.realpath('/tmp')) / 'claude'
    if inside(temporary, shared):
        raise ValueError('shared temporary folder')
    deny += [shared, home / '.npm/_logs', home / '.claude.json']
    if config != home / '.claude':
        deny.append(home / '.claude/debug')
    kept = {config, home / '.claude.json'} if config == home / '.claude' else {config}
    agents = [home / name for name in sorted(os.listdir(home)) if name.startswith(AGENT_FOLDERS)]
    if family == 'antigravity':
        kept.update(path for path in agents if path.name.startswith('.antigravity'))
    import quota_probe
    recorded = [Path(folder) for entry in quota_probe.canonical_config(inventory=True).values()
                for folder in entry['configs'].values() if folder]
    hidden = [home / name for name in READ_DENIED]
    hidden += [literal(path) for path in dict.fromkeys((*(home / name for name in DEFAULT_FOLDER.values()), *agents,
                                                        *recorded)) if path not in kept]
    hidden += map(Path, settings['read_denied'])
    readable = [path for path in (config, worktree, common, temporary) if any(path != item and item in path.parents
                                                                             for item in hidden)]
    hosts = dict.fromkeys((API_HOST, *PROVIDER_HOSTS[family], *settings['hosts']))
    return {
        'network': {'allowedDomains': [host for host in hosts if host not in PUSH_HOSTS],
                    'deniedDomains': sorted(PUSH_HOSTS), 'allowUnixSockets': [], 'allowAllUnixSockets': False,
                    'allowLocalBinding': False},
        'filesystem': {'denyRead': list(map(str, hidden)), 'allowRead': list(map(str, readable)),
                       'allowWrite': list(dict.fromkeys(map(str, write))), 'denyWrite': list(map(str, deny))},
        'allowAppleEvents': False, 'enableWeakerNetworkIsolation': False, 'enableWeakerNestedSandbox': False,
        'allowPty': False,
    }


def check_srt(path, writable, search):
    """Refuse a recorded `srt` that another user or a sandboxed run could have rewritten, and a search path with a
    folder a sandboxed run can write: `srt` starts programs by name (`env`, `bash`) before its sandbox exists."""
    if os.path.realpath(path) != str(path):
        raise ValueError('srt is a link')
    with git_metadata.opened(path.parent, directory=True, search=True) as folder:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        try:
            info, first = os.fstat(fd), os.read(fd, 512).split(b'\n', 1)[0]
        finally:
            os.close(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022
            or not info.st_mode & 0o111):
        raise ValueError('unsafe srt')
    if any(os.path.lexists(folder / '.git') for folder in path.parents):
        raise ValueError('srt inside a repository')
    modules = [folder for folder in path.parents if folder.name == 'node_modules']
    package = modules[-1] if modules else path.parent
    if any(inside(path, folder) or inside(folder, package) for folder in writable):
        raise ValueError('writable srt')
    for entry in search.split(os.pathsep):
        if not os.path.isabs(entry) or any(inside(item, folder) for item in (entry, os.path.realpath(entry))
                                           for folder in writable):
            raise ValueError('unsafe search path')
    programs = ['env', 'bash'] + ([] if sys.platform == 'darwin' else ['bwrap', 'socat', 'rg'])
    if first.startswith(b'#!'):
        words = first[2:].decode().split()
        if words[0] == '/usr/bin/env' and len(words) == 2:
            programs.append(words[1])
        elif len(words) == 1:
            programs.append(words[0])
        else:
            raise ValueError('unknown interpreter')
    for name in programs:
        program = shutil.which(name, path=search)
        if program is None or not os.path.isabs(program):
            raise ValueError('missing program')
        real = os.path.realpath(program)
        info = os.stat(real)
        if (info.st_uid not in (0, os.getuid()) or info.st_mode & 0o002
                or any(inside(item, folder) for item in (program, real) for folder in writable)
                or any(in_repository(item) for item in (program, real))):
            raise ValueError('unsafe program')


def in_repository(path):
    """Whether a path lies in a git work tree, which an earlier run could have written. Homebrew's prefix is one."""
    return any(os.path.lexists(folder / '.git') for folder in Path(path).parents if folder != Path('/opt/homebrew'))


def probe(srt, args, env):
    """One bounded, quiet `srt` call before the run: its version, or the generated policy around `true`."""
    return subprocess.run([srt, *args], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=PROBE_SECONDS)


def sweep(folder):
    """Remove policy files whose run was killed before it could; a live run holds the lock on its own."""
    for name in os.listdir(folder):
        if not POLICY.fullmatch(name):
            continue
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        except OSError:
            continue
        try:
            if time.time() - os.fstat(fd).st_mtime > 60:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.unlink(name, dir_fd=folder)
        except OSError:
            pass
        finally:
            os.close(fd)


class Run:
    """One wrapped run: `prefix` goes before the original argv, `env` over its environment; `close` removes the rest."""

    def __init__(self):
        self.prefix, self.env, self.name, self.lock, self.temporary = [], {}, None, None, None

    def start(self, family, argv, env, settings):
        home, root = dr.account_home(), dr.consent_root()
        if sys.platform not in PLATFORMS or root is None or env.get('HOME') != str(home):
            raise ValueError('unsupported')
        found = checkout(argv)
        config = config_folder(family, argv, env, home)
        for folder, private in (('logs', False), ('state/review-posting', True)):
            with dr.data_folder(folder, create=True, private=private):
                pass
        temporary = Path(os.path.realpath(env.get('TMPDIR') or '/tmp')) / ('fnl-run-' + secrets.token_hex(8))
        os.mkdir(temporary, 0o700)
        self.temporary = temporary
        body = policy(family, config, settings, home, root, found, temporary)
        check_srt(settings['srt'], body['filesystem']['allowWrite'], env.get('PATH', ''))
        name = 'policy-' + secrets.token_hex(8) + '.json'
        with dr.data_folder(STATE, create=True, private=True) as folder:
            sweep(folder)
            self.name = name
            dr.atomic_write(folder, name, json.dumps(body).encode())
            self.lock = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        srt, options = str(settings['srt']), ['--settings', str(root / STATE / name), '--']
        # `srt` sets the child's TMPDIR from CLAUDE_CODE_TMPDIR, else to a folder shared by every sandbox.
        self.env = {'TMPDIR': str(temporary), 'CLAUDE_CODE_TMPDIR': str(temporary)}
        version = probe(srt, ['--version'], {**env, **self.env})
        if version.returncode or version.stdout.decode().strip() != settings['version']:
            raise ValueError('srt changed')
        # A dry run tells a refused policy from a failed child: `srt` exits 1 for both.
        if probe(srt, [*options, *MARK, '/usr/bin/true'], {**env, **self.env}).returncode:
            raise ValueError('policy refused')
        self.prefix = [srt, *options, *MARK]

    def close(self):
        if self.name is not None:
            try:
                with dr.data_folder(STATE, private=True) as folder:
                    os.unlink(self.name, dir_fd=folder)
            except (OSError, ValueError):
                pass
        if self.lock is not None:
            os.close(self.lock)
        if self.temporary is not None:
            shutil.rmtree(self.temporary, ignore_errors=True)
        self.name = self.lock = self.temporary = None


def prepare(family, argv, env):
    """A `Run` to launch behind, or None when the sandbox is off or does not cover this run. A covered run that cannot
    be wrapped is refused: nothing here judges whether its command line would be safe without the sandbox."""
    settings = configuration()
    if settings is None or not covers(family, argv):
        return None
    if shutil.which(argv[0], path=env.get('PATH')) is None:
        raise ValueError('missing command')  # `srt` would report it as the child's own exit
    run = Run()
    try:
        run.start(family, argv, env, settings)
    except BaseException as error:
        run.close()
        if isinstance(error, Exception):
            raise Unavailable from None
        raise
    return run
