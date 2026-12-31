"""The opt-in shared sandbox of delegated runs (docs/rules/exceptions.md, "Shared sandbox").

Reads `## Sandbox` in canonical host.md, builds one `srt` policy per run from it and the run's checkout (never from a
repository file), checks the recorded `srt`, and returns the launch prefix. While it is on, a covered run starts inside
it or not at all. Importing this module does nothing.
"""
import contextlib
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
from fnmatch import fnmatchcase
import hashlib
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
import settings as machine_settings
import run_env

SECTION = '## Sandbox'
UNAVAILABLE = 'delegate_env: refused: the shared sandbox is on but could not be applied'
# The causes a refusal may name: the fixed messages this module raises, matched by exact string. Any other error is
# `unknown`; no exception text, path, argument or environment value ever reaches the line an agent reads.
CAUSES = ('another checkout', 'another install', 'unknown install', 'srt changed', 'policy refused', 'missing command',
          'unsupported', 'unsupported platform, data root or HOME', 'refused settings', 'not executable',
          'output outside sandbox', 'nested sandbox', 'login blocked in the sandbox', 'self-test failed in the sandbox',
          'missing Git folder', 'no checkout')
FIX = {'another checkout': 'start the run from inside the checkout it works on',
       'no checkout': "start the run from inside the repository's checkout",
       'missing Git folder': "run git worktree repair with the worktree's path from the main checkout",
       'output outside sandbox': "write the last message under the run's worktree or the data root's logs/",
       'nested sandbox': 'use the shared-sandbox form in references/agents/codex.md',
       'login blocked in the sandbox': 'finish the run with --outcome blocked --blocked-by login, then route again',
       'self-test failed in the sandbox': 'finish the run with --outcome blocked --blocked-by sandbox, then route again'}
REPORT = 'do not turn the sandbox off: report this line to the user, who can run /setup doctor'
# The heavy-job lock files `heavy_run.py` opens in the plugin's fixed folder: each one writable, never the folder.
LOCK_FILES = ('heavy.lock', 'heavy-2.lock', 'heavy-intent.lock', *(f'light-{index}.lock' for index in range(1, 7)))
# Linux joins when a recorded run proves the policy there: `srt` expands a `**` deny once, at launch, so a project
# settings folder created later in a nested folder would stay writable.
PLATFORMS = ('darwin',)
STATE = 'state/sandbox'
RECEIPTS = 'state/verification'  # a run may write its own dispatch's receipt here, that one file only
DISPATCH_ID = re.compile(r'd[0-9]{8}-[0-9]{6}-[0-9a-f]{4}')  # the ids `ledger.py start` writes
POLICY = re.compile(r'policy-[0-9a-f]{16}\.json')
PROBE_SECONDS = 30
SETTINGS_LIMIT = 262144
SETTINGS_NAMES = ('--settings', '-settings')  # agy takes both
# `srt` puts the first 100 characters of the command it runs into the system log's violation entries and its proxy's
# user name. This constant fills them, so no part of a brief does.
MARK = ['/usr/bin/env', 'FNL_SHARED_SANDBOX_RUN=' + '-' * 100]
# `srt` exits 0 when its command ended by SIGTERM or SIGINT and 1 for any other signal. This shell stays its command and
# turns the signal into the usual 128 + number, so a stopped run never reads as a finished one.
KEEP_EXIT = ['/bin/sh', '-c', 'trap : INT TERM; /usr/bin/env "$@"; exit $?', 'sh']
# Family -> the recorded real run that proved it (spec part J test 10). A family that is not here is "unverified".
RECORDED_RUNS = {
    'claude': 'macOS, srt 0.0.83, Claude Code 2.1.333, 04/12/2026',
    'codex': 'macOS, srt 0.0.83, Codex 0.173.0, 04/12/2026',
    'antigravity': 'macOS, srt 0.0.83, Antigravity CLI 1.5.23, 04/12/2026',
}

HOST = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]')
# Allowed only when the user lists it (spec decision B7): a run can then push. The other two names reach the same Git
# service and stay denied, so there is one way there, with `gh`'s login.
PUSH_HOST = 'github.com'
PUSH_HOSTS = {PUSH_HOST, 'www.github.com', 'ssh.github.com'}
# A run cannot read ~/.ssh, so git reaches GitHub over HTTPS whatever address the remote has.
PUSH_CONFIG = (('url.https://github.com/.insteadOf', 'git@github.com:'),
               ('url.https://github.com/.insteadOf', 'ssh://git@github.com/'),
               ('http.https://github.com/.sslVerify', 'true'),  # the login goes there
               ('credential.helper', ''),  # others would also save the login of `srt`'s proxy
               ('credential.https://github.com.helper', '!gh auth git-credential'))
PUSH_URL = re.compile(r'(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)'
                      r'([A-Za-z0-9-]+/[A-Za-z0-9_.-]+/?)', re.I | re.A)
# One entry of a Git configuration file, as Git reads it: a section header, a name with its raw value, or both.
CONFIG_ENTRY = re.compile(r'[ \t\r]*(?:\[(?:"(?:\\[^\n]|[^"\\\n])*"|[^]"\n])*\][ \t\r]*)*'
                          r'(?:([A-Za-z][A-Za-z0-9-]*)[ \t]*(?:=((?:\\[btn"\\\n]|"(?:\\[btn"\\\n]|[^"\\\n])*"|[^"\\#;\n])*)'
                          r'(?:[#;][^\n]*)?)?|[#;][^\n]*)?(?:\n|\Z)')
API_HOST = 'api.github.com'
# Each family's recorded run is in the spec, part E7.
PROVIDER_HOSTS = {
    'claude': ('api.anthropic.com', 'platform.claude.com'),
    'codex': ('api.openai.com', 'chatgpt.com', 'auth.openai.com'),
    'antigravity': ('cloudcode-pa.googleapis.com', 'daily-cloudcode-pa.googleapis.com', 'www.googleapis.com',
                    'oauth2.googleapis.com', 'accounts.google.com'),
}
# Go programs (`gh`) ask macOS's certificate service, which the sandbox blocks, unless this names a file of roots.
SYSTEM_ROOTS = Path('/etc/ssl/cert.pem')
# One small file each program opens for writing in every session and cannot work without, though it only writes the
# same content again. Other sessions read it, so it is put back when a run leaves anything else there.
KEPT_FILE = {'codex': 'installation_id', 'antigravity': 'antigravity-cli/bin/agentapi'}
AGY_TEMPORARY = '.agentapi.?*.tmp'  # one name with a nonempty random part, never a subtree
AGY_TEMPORARY_AGE = 10  # give a session outside the sandbox time to rename its temporary file
# Every shell of a run reads this first. macOS `mktemp` takes the account's shared folder, not TMPDIR, unless told.
SHELL = ('mktemp() { case " $* " in *XXX*) command mktemp "$@";; *) command mktemp -p "$TMPDIR" "$@";; esac; }\n'
         if sys.platform == 'darwin' else '')
# The Antigravity CLI also points its commands at a proxy of its own, which cannot reach a host from inside the
# sandbox. Its shells go back to `srt`'s proxy, still named by ALL_PROXY, and to the system's roots.
AGY_SHELL = ('case "$ALL_PROXY" in http://*) export HTTP_PROXY="$ALL_PROXY" HTTPS_PROXY="$ALL_PROXY" '
             'http_proxy="$ALL_PROXY" https_proxy="$ALL_PROXY";; esac\n'
             'unset CURL_CA_BUNDLE REQUESTS_CA_BUNDLE NODE_EXTRA_CA_CERTS GIT_SSL_CAINFO SSL_CERT_FILE\n'
             f'[ ! -r {SYSTEM_ROOTS} ] || export SSL_CERT_FILE={SYSTEM_ROOTS}\n')
# Session, log and cache folders inside the family's config folder. Folders whose files
# another session would execute (shell snapshots, session environments, codex's tmp) are left out on purpose.
# Codex holds a lock in `thread-writer-locks` for every session it saves, and starts none without it.
WRITABLE = {
    'claude': ('projects', 'sessions', 'debug', 'logs', 'cache'),
    'codex': ('sessions', 'archived_sessions', 'thread-writer-locks', 'log', 'cache'),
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
                                                             'plugin_data', 'skills', 'builtin',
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

TREE_LIMIT = 20000
SYSTEM_GROUPS = {0, 1, 80}  # macOS: wheel, daemon and admin

BYPASS = {'--dangerously-bypass-approvals-and-sandbox', '--dangerously-skip-permissions', '--yolo'}
SHELLS = {'sh', 'bash', 'zsh', 'dash', 'ksh', 'fish'}


def cause_of(error):
    """The fixed cause for an error: its own fixed message when that is in `CAUSES`, else `unknown`."""
    text = str(error) if type(error) in (ValueError, git_metadata.NoCheckout) else ''
    return text if text in CAUSES else 'unknown'


class Unavailable(ValueError):
    """The shared sandbox is on and covers this run, but could not be applied; `cause` comes from `CAUSES` or is
    `unknown`."""

    def __init__(self, cause='unknown'):
        cause = cause if cause in CAUSES else 'unknown'
        super().__init__(cause)
        self.cause = cause


def refusal(cause):
    """The one line an agent sees: fixed text, the fixed cause, and what to do (never how to turn the sandbox off)."""
    cause = cause if cause in CAUSES else 'unknown'
    return f'{UNAVAILABLE} (cause: {cause}); {FIX.get(cause, REPORT)}'


def switched_off():
    return os.environ.get('FNL_SHARED_SANDBOX', '').lower() == 'off'


def folders(value):
    """Literal absolute folders only: no pattern, no relative part, and nothing host.md would not read back as it is
    (a line separator, a space at the end, a comment mark)."""
    result = value.split(', ')
    for folder in result:
        path = Path(folder)
        if (not path.is_absolute() or '..' in path.parts or str(path) != folder or not folder.isprintable()
                or folder != folder.strip() or '<!--' in folder or '-->' in folder):
            raise ValueError('refused folder')
        literal(folder)
    return result


def literal(path):
    """`srt` reads these characters as a pattern, so a path that holds one could widen the policy."""
    if re.search(r'[*?\[\]\x00-\x1f\x7f]', str(path)):
        raise ValueError('refused path')
    return path


def reading(text):
    """Read supplied legacy Markdown without the runtime switch (also used by setup)."""
    snap = machine_settings.Snapshot()
    snap.text = text
    return machine_settings.sandbox(snap, environment=False)


def malformed(text):
    snap = machine_settings.Snapshot()
    snap.text = text
    return machine_settings.sandbox_malformed(snap)


def configuration():
    return machine_settings.sandbox()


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


def values(argv, *names, joined_short=False):
    """Every value the command line gives an option, in both spellings."""
    found = []
    for index, item in enumerate(argv):
        if item in names:
            found.append(argv[index + 1] if index + 1 < len(argv) else '')
        found += [item[len(name) + 1:] for name in names if len(name) > 2 and item.startswith(name + '=')]
        if joined_short:
            found += [item[2:].removeprefix('=') for name in names
                      if len(name) == 2 and item.startswith(name) and item != name]
    return found


def covers(family, argv):
    """Claude Code, Codex and the Antigravity CLI. Any other Antigravity command is refused, the desktop transport
    included: it cannot run inside the sandbox, and only the command the user confirmed may start outside it
    (`desktop_command`)."""
    if family != 'antigravity':
        return family in PROVIDER_HOSTS
    command = agent_command(argv)
    via = set(values(command, '--via'))
    names = [Path(item).name for item in command[:2]]
    cli_runner = names[:1] == ['agybird.mjs'] or names == ['node', 'agybird.mjs']
    if names[:1] == ['agy'] or via == {'cli'} or (cli_runner and not via):
        return True
    raise ValueError('not the Antigravity CLI')


def settings_file(value):
    """The bytes of a `--settings` file; OSError or ValueError for anything but a regular file of a sane size."""
    with open(os.open(value, os.O_RDONLY | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > SETTINGS_LIMIT:
            raise ValueError('refused settings')
        return stream.read(SETTINGS_LIMIT + 1)


def pin_settings(family, argv):
    """`argv` with every `--settings` file replaced by a private copy, so the program reads what `bypasses` checked, and
    the copies to give to `unpin`. A value that cannot be read stays, and `bypasses` refuses it."""
    argv, copies = list(argv), []
    if family not in ('claude', 'antigravity'):
        return argv, copies
    try:
        for index, item in enumerate(argv):
            name = next((name for name in SETTINGS_NAMES if item.startswith(name + '=')), None)
            place, start = (index, name + '=') if name else (index + 1, '')
            if not name and item not in SETTINGS_NAMES or place >= len(argv):
                continue
            value = argv[place][len(start):]
            if value.lstrip().startswith('{'):
                continue
            try:
                data = settings_file(value)
            except (OSError, ValueError):
                continue
            copy = 'policy-' + secrets.token_hex(8) + '.json'  # `sweep` removes one that a killed run left
            with dr.data_folder(STATE, create=True, private=True) as folder:
                sweep(folder)
                copies.append((copy, None))
                dr.atomic_write(folder, copy, data)
                copies[-1] = copy, os.open(copy, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
                fcntl.flock(copies[-1][1], fcntl.LOCK_EX | fcntl.LOCK_NB)
            argv[place] = start + str(dr.consent_root() / STATE / copy)
    except BaseException:
        unpin(copies)
        raise
    return argv, copies


def unpin(copies):
    for name, lock in copies:
        remove_state(name)
        if lock is not None:
            os.close(lock)


def settings_bypass(value, family='claude'):
    """True when a `--settings` value (inline JSON or a file) sets the host's own command sandbox to anything but
    `true`, or cannot be read in full here, since the child might still read it."""
    try:
        found = json.loads(value if value.lstrip().startswith('{') else settings_file(value).decode())
        if family == 'antigravity':
            return found.get('enableTerminalSandbox', True) is not True
        return found.get('sandbox', {}).get('enabled', True) is not True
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
    if family not in ('claude', 'antigravity'):
        return False
    if re.fullmatch(r'claude.*|agy|.+\.mjs', program_name(argv) or ''):
        argv = agent_command(argv)  # the brief after its `--` is not an option
    return any(settings_bypass(value, family) for value in values(argv, *SETTINGS_NAMES))


def config_folder(family, argv, env, home):
    """The config folder this run uses: the default install's, or one the quota config records, named explicitly or by
    a `claude<suffix>` or `codex<suffix>` command. Any other is refused: `every_writable` would not know that a run can
    write there."""
    default = home / DEFAULT_FOLDER[family]
    name = program_name(argv)
    if family == 'antigravity':
        return default
    explicit = env.get({'claude': 'CLAUDE_CONFIG_DIR', 'codex': 'CODEX_HOME'}[family])
    if name == family:
        folder = Path(explicit) if explicit else default
        if folder not in installs(family, home):
            raise ValueError('unknown install')
    elif name and name.startswith(family):
        import quota_probe
        recorded = quota_probe.canonical_config(inventory=True).get(family, {}).get('configs', {})
        labels = [name[len(family):], *([name] if family == 'claude' else [])]
        found = {recorded[label] for label in labels if label != 'default' and recorded.get(label)}
        if len(found) != 1:
            raise ValueError('unknown install')
        folder = Path(found.pop())
        if explicit and Path(explicit) != folder:
            raise ValueError('another install')
    else:
        raise ValueError('unknown command')
    run_env.checked_config_dir(folder)
    return folder


def checkout_dirs(path):
    """`git_metadata.checkout_dirs`, naming the case where a worktree's `.git` file leads to a folder that is gone."""
    try:
        return git_metadata.checkout_dirs(path)
    except FileNotFoundError:
        path = Path(os.path.abspath(path))
        dot = next((folder / '.git' for folder in (path, *path.parents) if os.path.lexists(folder / '.git')), None)
        if dot is not None and dot.is_file():
            git = Path(os.path.abspath(dot.parent / git_metadata.bounded(dot, 4096).decode().strip()[len('gitdir: '):]))
            if git.parent.name == 'worktrees' and not os.path.lexists(git):
                raise ValueError('missing Git folder') from None
        raise


def checkout(argv):
    """(worktree, git folder, common folder) of the working folder; a run pointed at another checkout is refused."""
    found = checkout_dirs(os.getcwd())
    for index, item in enumerate(argv):
        target = None
        if item in ('-C', '--cd', '--cwd') and index + 1 < len(argv):
            target = argv[index + 1]
        elif item.startswith(('--cd=', '--cwd=')):
            target = item.split('=', 1)[1]
        if target is not None and checkout_dirs(target)[0] != found[0]:
            raise ValueError('another checkout')
    return found


def config_value(raw):
    """A raw value as Git reads it, with a space for any space or escaped control character in it: no address has one."""
    value, quoted, space = '', False, False
    for item in re.findall(r'\\[\s\S]|[\s\S]', raw):
        if item in ' \t\r' and not quoted:
            space = value != ''  # dropped at the start and at the end
            continue
        value += ' ' if space else ''
        space = False
        if item == '"':
            quoted = not quoted
        elif item != '\\\n':
            value += item[1] if item in ('\\"', '\\\\') else item if len(item) == 1 and item not in ' \t\r' else ' '
    return value.partition('\0')[0]  # where Git's own string ends


def push_config(common):
    """Git settings for a run that may push. Git applies the longest matching address rule, so the whole address of each
    GitHub remote of this repository is a rule of its own, above every rule of the user's for a host or an owner."""
    found, rules = {}, []
    with contextlib.suppress(OSError, ValueError):  # the general rules are enough for most
        config = git_metadata.bounded(Path(common) / 'config', 1 << 20)
        config, at = config.decode('utf-8-sig', 'replace').replace('\r\n', '\n') + '\n', 0  # Git ends a file so too
        while at < len(config) and (entry := CONFIG_ENTRY.match(config, at)):  # Git refuses a file that stops this early
            at = entry.end()
            if (entry[1] or '').lower() in ('url', 'pushurl') and (url := PUSH_URL.fullmatch(config_value(entry[2] or ''))):
                found[url[0]] = url[1]
    for url, name in found.items():
        target = 'https://github.com/' + name
        rules += [(f'url.{target}.insteadOf', url), (f'url.{target}.pushInsteadOf', url),
                  (f'http.{target}.sslVerify', 'true')]
    return (*PUSH_CONFIG, *rules)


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


def host_folders(family, config, home):
    """The session, log and cache folders one install of a family may write."""
    caches = home / ('Library/Caches' if sys.platform == 'darwin' else '.cache')
    return [*(config / name for name in WRITABLE[family]),
            *([caches / 'claude-cli-nodejs'] if family == 'claude' else [])]


def installs(family, home):
    """The config folders of a family's default install and of those the quota config records."""
    import quota_probe
    recorded = quota_probe.canonical_config(inventory=True).get(family, {}).get('configs', {})
    return [home / DEFAULT_FOLDER[family], *(Path(folder) for folder in recorded.values() if folder)]


def plugin_folders(home):
    """The `plugins` folder of every recorded Claude Code install. No run of any family may write there, and the auto mode
    rule accepts only a wrapper from there (`claude_rules_setup.auto_rule`): one list for both."""
    return [folder / 'plugins' for folder in dict.fromkeys(installs('claude', home))]


def shared_config(family, config, home):
    """The `config.toml` of another recorded Codex install that this install's own is a link to, or None. A run may read
    that one file; one that another user can write, or that has a second name, stays hidden with the rest."""
    link = config / 'config.toml'
    if family != 'codex' or not link.is_symlink():
        return None
    target = Path(os.path.realpath(link))
    if target not in [folder / 'config.toml' for folder in installs('codex', home) if folder != config]:
        return None
    try:
        info = os.lstat(target)
    except OSError:
        return None
    safe = (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022
            and info.st_nlink == 1)
    return target if safe else None


def hidden_config(family, config, body):
    """Whether this Codex install's `config.toml` is a link to a place that its policy, `body`, hides."""
    link, files = config / 'config.toml', body['filesystem']
    if family != 'codex' or not link.is_symlink():
        return False
    target = os.path.realpath(link)
    return (any(inside(target, folder) for folder in files['denyRead'])
            and not any(inside(target, path) for path in files['allowRead']))


def every_writable(settings, home, root):
    """What some run inside the sandbox can write on this machine, of any family and recorded install, beside a
    checkout: a program there could have been planted by an earlier run of another family."""
    return [root / 'logs', root / 'state/review-posting', *map(Path, settings['writable']),
            *dict.fromkeys(path for family in WRITABLE for config in installs(family, home)
                           for path in host_folders(family, config, home))]


def receipt_file(root, dispatch):
    """The run's own verification receipt, a file and never its folder, or None with no dispatch id. The id is the one
    the wrapper validated; nothing from the repository names it."""
    if dispatch is None:
        return None
    if not isinstance(dispatch, str) or not DISPATCH_ID.fullmatch(dispatch):
        raise ValueError('refused dispatch id')
    return root / RECEIPTS / (dispatch + '.json')


def policy(family, config, settings, home, root, found, temporary, dispatch=None):
    """The `srt` settings for one run: paths and host names only."""
    worktree, git, common = found
    locks = [dr.default_root() / name for name in LOCK_FILES]
    receipt = receipt_file(root, dispatch)
    write = [worktree, common, root / 'logs', root / 'state/review-posting', *locks, *([receipt] if receipt else []),
             temporary, *host_folders(family, config, home), *map(Path, settings['writable'])]
    for path in write:
        # A writable folder replaced by a link in an earlier run would move the write access somewhere else.
        if os.path.realpath(literal(path)) != str(path):
            raise ValueError('refused writable path')
    try:
        with dr.anchor_folder(create=True) as folder:
            for name in LOCK_FILES:
                # A missing name is created now as a private regular file, so the grant below is never a folder's.
                with contextlib.suppress(FileExistsError):
                    os.close(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder))
    except (OSError, ValueError) as error:
        raise ValueError('refused writable path') from error
    for path in locks:
        # A lock file hard-linked to another name would grant write access to that other file, and the runtime turns
        # each path into a subtree grant, so a folder at a lock name would make everything below it writable.
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise ValueError('refused writable path')
    own = {root / 'logs', root / 'state/review-posting', *locks, receipt}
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
    # The subtree grant of a lock file still allows writing and truncating it; this denies removing or replacing it
    # and anything below its name (`<name>/**` would deny the file itself).
    deny += [path / '*' for path in locks]
    deny += [config / name for name in WRITE_DENIED[family]]
    deny += [folder for folder in plugin_folders(home) if folder not in deny]
    if receipt:
        # `srt` grants a path as a subtree; with nothing allowed below the pinned file the run can rewrite it but not
        # remove it or put a folder there (checked on srt 0.0.83: `<file>/**` would deny the file itself).
        deny.append(receipt / '*')
    agy = family == 'antigravity'
    if family in KEPT_FILE:
        kept_file = literal(config / KEPT_FILE[family])
        if os.path.realpath(kept_file) != str(kept_file) or any(
                inside(kept_file, folder) or inside(folder, kept_file.parent) and agy for folder in write):
            raise ValueError('refused writable path')  # nothing else in Antigravity's folder of programs is writable
        write.append(kept_file)
        if agy:
            pattern = kept_file.with_name(AGY_TEMPORARY)
            write.append(pattern)
            # srt also reads a glob literally when a path with that spelling exists.
            deny.append(pattern / '*')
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
    shared_file = shared_config(family, config, home)
    readable += [shared_file] if shared_file else []
    hosts = dict.fromkeys((API_HOST, *PROVIDER_HOSTS[family], *settings['hosts']))
    denied = PUSH_HOSTS - ({PUSH_HOST} & set(hosts))
    return {
        'network': {'allowedDomains': [host for host in hosts if host not in denied],
                    'deniedDomains': sorted(denied), 'allowUnixSockets': [], 'allowAllUnixSockets': False,
                    'allowLocalBinding': True},  # tests start local servers; the Antigravity CLI is one
        'filesystem': {'denyRead': list(map(str, hidden)), 'allowRead': list(map(str, readable)),
                       'allowWrite': list(dict.fromkeys(map(str, write))), 'denyWrite': list(map(str, deny))},
        'allowAppleEvents': False, 'enableWeakerNetworkIsolation': False, 'enableWeakerNestedSandbox': False,
        'allowPty': agy,  # its command tool starts every shell in a terminal
    }


def check_file(path, package, writable):
    """The first line of a recorded script that neither another user nor a sandboxed run could have rewritten, its
    package folder included."""
    path = Path(path)
    if os.path.realpath(path) != str(path):
        raise ValueError('a link, not the file itself')
    if any(os.path.lexists(folder / '.git') for folder in path.parents):
        raise ValueError('inside a git work tree')
    with git_metadata.opened(path.parent, directory=True, search=True) as folder:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        try:
            info, first = os.fstat(fd), os.read(fd, 512).split(b'\n', 1)[0]
        finally:
            os.close(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
        raise ValueError('not a regular file that only its owner can write')
    if any(inside(path, folder) or inside(folder, package) for folder in writable):
        raise ValueError('inside a folder a run can write')
    steps(package)
    check_tree(package)
    return first, info


# The folders of macOS's own programs that its default search path goes through.
CRYPTEXES = ('/System/Cryptexes', '/System/Volumes/Preboot/Cryptexes')


def open_to_others(info):
    """Whether another ordinary user can change this file or folder. On macOS the groups of root and of the admins may:
    Homebrew's folders, `/Applications` and `/var/run` belong to them, and their members can act as root."""
    others = info.st_mode & 0o022
    if sys.platform == 'darwin' and info.st_gid in SYSTEM_GROUPS:
        others &= 0o002
    return bool(others) or info.st_uid not in (0, os.getuid())


def steps(path):
    """Everything a lookup of this path goes through: each folder and link entered, also before a `..`, then the path
    without links. ValueError when another ordinary user can change one of them, or add a name at the end of it."""
    def shared(folder):
        # A root-owned sticky folder, as /tmp is: others add names there but change only their own.
        info = os.lstat(folder)
        return stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)

    def system(folder, info):
        # These two folders are open to all by mode, yet SIP refuses every write to them.
        return (sys.platform == 'darwin' and stat.S_ISDIR(info.st_mode) and info.st_uid == 0
                and folder in CRYPTEXES and not os.access(folder, os.W_OK))

    rest, current, passed, links = list(Path(path).parts[1:]), '/', [], 0
    while rest:
        name = rest.pop(0)
        if name == '..':
            current = os.path.dirname(current)
            continue
        item = os.path.join(current, name)
        passed.append(item)
        try:
            info = os.lstat(item)
        except (FileNotFoundError, NotADirectoryError):
            if shared(current):
                raise ValueError('another user could create it') from None
            return [*passed, os.path.join(item, *rest)]
        if stat.S_ISLNK(info.st_mode):
            links += 1
            if info.st_uid not in (0, os.getuid()) or links > 40:
                raise ValueError('another user can write it')
            target = Path(os.readlink(item))
            rest = [*(target.parts[1:] if target.is_absolute() else target.parts), *rest]
            current = '/' if target.is_absolute() else current
            continue
        if open_to_others(info) and not shared(item) and not system(item, info):
            raise ValueError('another user can write it')
        current = item
    if shared(current):
        raise ValueError('another user can add a name in it')
    return [*passed, current]


def check_tree(package):
    """Refuse a package folder with anything another user can change or a link that leaves it: the script loads its
    code from there."""
    def stop(error):
        raise error
    count = 0
    for folder, names, files in os.walk(package, onerror=stop):
        for name in (*names, *files):
            item, count = Path(folder, name), count + 1
            info = os.lstat(item)
            if count > TREE_LIMIT:
                raise ValueError('its folder holds too many files to check')
            if stat.S_ISLNK(info.st_mode):
                # Every hop stays in the folder; an absolute target enters it through the folders above.
                *hops, end = map(Path, steps(item))
                if package not in end.parents or any(package not in (hop, *hop.parents) and hop not in package.parents
                                                     for hop in hops):
                    raise ValueError('a link in its folder leads out of it')
            elif open_to_others(info):
                raise ValueError('another user can write a file in its folder')


def check_programs(names, writable, search):
    """Refuse a search path with a folder a sandboxed run can write, and a program it would find that such a run, or
    another user, could have written. Every folder and link on the way counts."""
    for entry in search.split(os.pathsep):
        try:
            reached = steps(entry)
        except ValueError:
            raise ValueError('another user can write a PATH entry') from None
        if not os.path.isabs(entry) or any(inside(item, folder) for item in reached for folder in writable):
            raise ValueError('a PATH entry is relative or inside a folder a run can write')
    for name in names:
        program = shutil.which(name, path=search)
        if program is None or not os.path.isabs(program):
            raise ValueError(f'{Path(name).name} was not found')
        try:
            reached = steps(program)
        except ValueError:
            raise ValueError(f'another user can write {Path(name).name}') from None
        if any(inside(item, folder) for item in reached for folder in writable):
            raise ValueError(f'{Path(name).name} is inside a folder a run can write')
        if any(map(in_repository, reached)):
            raise ValueError(f'{Path(name).name} is inside a git work tree')


def check_srt(path, writable, search):
    """Refuse a recorded `srt` that another user or a sandboxed run could have rewritten, and the same for what it
    starts by name (`env`, `bash`, its interpreter) before its sandbox exists."""
    modules = [folder for folder in path.parents if folder.name == 'node_modules']
    first, info = check_file(path, modules[-1] if modules else path.parent, writable)
    if not info.st_mode & 0o111:
        raise ValueError('not executable')
    programs = ['env', 'bash'] + ([] if sys.platform == 'darwin' else ['bwrap', 'socat', 'rg'])
    if first.startswith(b'#!'):
        words = first[2:].decode().split()
        if words[:1] == ['/usr/bin/env'] and len(words) == 2:
            programs.append(words[1])
        elif len(words) == 1:
            programs.append(words[0])
        else:
            raise ValueError('unknown interpreter')
    check_programs(programs, writable, search)


def desktop_command(family, argv, settings):
    """Whether this is the Antigravity desktop command the user confirmed in setup: that Node, then that script, with
    no launch wrapper before them."""
    return family == 'antigravity' and bool(settings['desktop']) and argv[:2] == settings['desktop']


def check_desktop(command, writable, search):
    """The same path rules for the one command that starts outside the sandbox: its Node, its script with the folder
    it imports from, and the `git` it starts by name."""
    node, script = command
    if os.path.realpath(node) != node:
        raise ValueError('a link, not the file itself')
    check_file(script, Path(script).parent, writable)
    check_programs([node, 'git'], writable, search)


def in_repository(path):
    """Whether a path lies in a git work tree, which an earlier run could have written. Homebrew's prefix is one."""
    return any(os.path.lexists(folder / '.git') for folder in Path(path).parents if folder != Path('/opt/homebrew'))


def file_state(path):
    """The mode and content of a small regular file, or None when there is none; ValueError for anything else."""
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            info, data = os.fstat(stream.fileno()), stream.read(4097)
    except FileNotFoundError:
        return None
    except OSError:
        raise ValueError('not a readable file') from None
    if not stat.S_ISREG(info.st_mode) or len(data) > 4096:
        raise ValueError('not a small regular file')
    return [stat.S_IMODE(info.st_mode), data.hex()]


def chmod_directory(path, mode, *, dir_fd=None):
    """Change a directory's mode without following a link, even when the directory has mode 0."""
    if os.chmod in os.supports_follow_symlinks:
        os.chmod(path, mode, dir_fd=dir_fd, follow_symlinks=False)
    else:
        # Linux can pin an inaccessible directory with O_PATH, but fchmod cannot use that descriptor.
        fd = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
        try:
            os.chmod(f'/proc/self/fd/{fd}', mode)
        finally:
            os.close(fd)


def restore_owner_access(path, *, dir_fd=None):
    """Restore owner access to directories before descending into them."""
    info = os.stat(path, dir_fd=dir_fd, follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode):
        return
    mode = stat.S_IMODE(info.st_mode)
    if mode & stat.S_IRWXU != stat.S_IRWXU:
        chmod_directory(path, mode | stat.S_IRWXU, dir_fd=dir_fd)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
    try:
        for name in os.listdir(fd):
            with contextlib.suppress(OSError):
                restore_owner_access(name, dir_fd=fd)
    finally:
        os.close(fd)


def remove_tree(path):
    """Try to remove a set-aside directory even when some directories have mode 0."""
    with contextlib.suppress(OSError, RecursionError):
        restore_owner_access(path)
        shutil.rmtree(path, ignore_errors=True)


def unlock(path):
    """Take away what keeps even its owner from replacing a path: file flags, an access list and a folder's mode."""
    info = os.lstat(path)
    if getattr(info, 'st_flags', 0):
        os.chflags(path, 0, follow_symlinks=False)
    if sys.platform == 'darwin':
        subprocess.run(['/bin/chmod', '-h', '-N', str(path)], env={}, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=PROBE_SECONDS)
    if stat.S_ISDIR(info.st_mode):
        chmod_directory(path, 0o700)


def put_back(path, kept):
    """Make a path what `file_state` said it was, whatever is there now, without following a link."""
    if os.path.lexists(path):
        unlock(path)
    try:
        if file_state(path) == kept:
            return
    except (OSError, ValueError):
        pass
    if os.path.lexists(path) and stat.S_ISDIR(os.lstat(path).st_mode):
        aside = path.with_name(path.name + '.' + secrets.token_hex(8))
        os.rename(path, aside)  # a folder inside it may refuse to be deleted; its name is free in any case
        remove_tree(aside)
    if kept is None:
        path.unlink(missing_ok=True)  # the program writes it again in its next session
        return
    new = path.with_name(path.name + '.' + secrets.token_hex(8))
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
        stream.write(bytes.fromhex(kept[1]))
        os.fchmod(stream.fileno(), kept[0])
    os.replace(new, path)


def remove_state(name):
    try:
        with dr.data_folder(STATE, private=True) as folder:
            os.unlink(name, dir_fd=folder)
    except (OSError, ValueError):
        pass


class KeptFile:
    """The one file a run may rewrite although other sessions of the program read it. Runs of one install overlap, so
    its state from before the first of them is in the private state folder until the last one ends. Every run puts that
    state back, and the next run does it for one that was killed. Only a run with no live peers removes temporary
    files."""

    def __init__(self, path, *, temporary_pattern=None):
        self.path, self.shared = path, None
        self.temporary_pattern = temporary_pattern
        if temporary_pattern is not None and os.path.realpath(literal(path.parent)) != str(path.parent):
            raise ValueError('refused writable path')
        self.name = 'kept-' + hashlib.sha256(str(path).encode()).hexdigest()[:16] + '.json'
        with self.folder() as folder:
            try:
                self.shared = os.open(self.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
            except FileNotFoundError:
                dr.atomic_write(folder, self.name, json.dumps(file_state(path)).encode())
                self.shared = os.open(self.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
            try:
                self.state = json.loads(os.read(self.shared, 16384))
                if self.alone():
                    put_back(path, self.state)
                    self.clean_temporary()
                fcntl.flock(self.shared, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BaseException:
                os.close(self.shared)
                raise

    @contextlib.contextmanager
    def folder(self):
        with dr.data_folder(STATE, create=True, private=True) as folder:
            fcntl.flock(folder, fcntl.LOCK_EX)  # held for a few file operations only
            try:
                yield folder
            finally:
                fcntl.flock(folder, fcntl.LOCK_UN)

    def alone(self):
        """Whether no other live run holds the recorded state."""
        try:
            fcntl.flock(self.shared, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    def clean_temporary(self):
        """Remove leftovers while holding the install's exclusive state lock."""
        if self.temporary_pattern is None:
            return
        folder = self.path.parent
        try:
            if os.path.realpath(folder) != str(folder):
                return
            names = os.listdir(folder)
        except OSError:
            return
        cutoff = time.time() - AGY_TEMPORARY_AGE
        for name in names:
            path = folder / name
            with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
                if fnmatchcase(name, self.temporary_pattern):
                    if path.lstat().st_mtime <= cutoff:
                        put_back(path, None)
                else:
                    original, _, suffix = name.rpartition('.')
                    if re.fullmatch(r'[0-9a-f]{16}', suffix) and (
                            original == self.path.name or fnmatchcase(original, self.temporary_pattern)):
                        remove_tree(path)

    def close(self):
        try:
            with self.folder() as folder:
                put_back(self.path, self.state)
                if self.alone():
                    self.clean_temporary()
                    os.unlink(self.name, dir_fd=folder)
        finally:
            os.close(self.shared)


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


def own_receipt(fd):
    """True when `fd` is a regular owner-only file with one link: the only thing the run's receipt name may be."""
    info = os.fstat(fd)
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            and not stat.S_IMODE(info.st_mode) & 0o077)


def pin_receipt(name):
    """Make the run's receipt an empty owner-only regular file before launch, or check the one there; True when made.

    `srt` grants a path as a subtree, so the name must already be one regular file: inside the sandbox the folder is
    not writable, and the run can write that file but not replace it. Anything else at the name refuses the run."""
    with dr.data_folder(RECEIPTS, create=True, private=True) as folder:
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600,
                         dir_fd=folder)
            made = True
        except FileExistsError:
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            except OSError:
                raise ValueError('policy refused') from None
            made = False
        try:
            if not own_receipt(fd):
                raise ValueError('policy refused')
        finally:
            os.close(fd)
    return made


def drop_receipt(name):
    """Remove the run's receipt when the run left it empty: no link followed, still regular, owned and empty."""
    try:
        with dr.data_folder(RECEIPTS, private=True) as folder:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            try:
                info = os.fstat(fd)
                if own_receipt(fd) and info.st_size == 0:
                    now = os.stat(name, dir_fd=folder, follow_symlinks=False)
                    if (now.st_dev, now.st_ino) == (info.st_dev, info.st_ino):
                        os.unlink(name, dir_fd=folder)
            finally:
                os.close(fd)
    except (OSError, ValueError):
        pass


class Run:
    """One wrapped run: `prefix` goes before the original argv, `env` over its environment; `close` removes the rest."""

    def __init__(self):
        self.prefix, self.env, self.name, self.lock, self.temporary = [], {}, None, None, None
        self.policy = None  # kept for the setup preview
        self.config = self.version = None  # these four are for `sandbox_self_test.py`
        self.own, self.writable = [], []
        self.kept = None
        self.receipt = None  # the receipt file this run made, removed again when the run leaves it empty

    def start(self, family, argv, env, settings):
        home, root = dr.account_home(), dr.consent_root()
        if sys.platform not in PLATFORMS or root is None or env.get('HOME') != str(home):
            raise ValueError('unsupported platform, data root or HOME')
        found = checkout(argv)
        config = config_folder(family, argv, env, home)
        for folder, private in (('logs', False), ('state/review-posting', True), (RECEIPTS, True)):
            with dr.data_folder(folder, create=True, private=private):
                pass  # made outside the sandbox: inside it the run may write only its own receipt file
        receipt = receipt_file(root, env.get('FNL_DISPATCH_ID'))
        if receipt is not None and pin_receipt(receipt.name):
            self.receipt = receipt.name
        temporary = Path(os.path.realpath(env.get('TMPDIR') or '/tmp')) / ('fnl-run-' + secrets.token_hex(8))
        os.mkdir(temporary, 0o700)
        self.temporary = temporary
        if family in KEPT_FILE:  # first: the policy refuses a link there, which a killed run may have left
            self.kept = KeptFile(config / KEPT_FILE[family],
                                 temporary_pattern=AGY_TEMPORARY if family == 'antigravity' else None)
        self.policy = body = policy(family, config, settings, home, root, found, temporary, env.get('FNL_DISPATCH_ID'))
        self.config, self.version = config, settings['version']
        self.own = [*found, temporary, *([receipt] if receipt else [])]
        self.writable = [*body['filesystem']['allowWrite'], *every_writable(settings, home, root)]
        check_srt(settings['srt'], self.writable, env.get('PATH', ''))
        name = 'policy-' + secrets.token_hex(8) + '.json'
        with dr.data_folder(STATE, create=True, private=True) as folder:
            sweep(folder)
            self.name = name
            dr.atomic_write(folder, name, json.dumps(body).encode())
            self.lock = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        srt, options = str(settings['srt']), ['--settings', str(root / STATE / name), '--']
        # `srt` sets the child's TMPDIR from CLAUDE_CODE_TMPDIR, else to a folder shared by every sandbox.
        self.env = {'TMPDIR': str(temporary), 'CLAUDE_CODE_TMPDIR': str(temporary),
                    'TMPPREFIX': str(temporary / 'zsh')}  # zsh keeps here documents in /tmp otherwise
        if SYSTEM_ROOTS.is_file():
            self.env['SSL_CERT_FILE'] = str(SYSTEM_ROOTS)
        if PUSH_HOST in body['network']['allowedDomains']:
            rules = push_config(found[2])
            self.env['GIT_CONFIG_COUNT'] = str(len(rules))
            for number, (key, value) in enumerate(rules):
                self.env.update({f'GIT_CONFIG_KEY_{number}': key, f'GIT_CONFIG_VALUE_{number}': value})
        if family == 'codex':
            # Its databases hold what later sessions read (memories, goals, a queue), so each run gets its own.
            (temporary / 'codex').mkdir(mode=0o700)
            self.env['CODEX_SQLITE_HOME'] = str(temporary / 'codex')
        shell = SHELL
        if family == 'antigravity':
            shell += AGY_SHELL
        (temporary / 'shell').write_text(shell)
        (temporary / '.zshenv').write_text('unset ZDOTDIR\n[ ! -r "$HOME/.zshenv" ] || . "$HOME/.zshenv"\n' + shell)
        # Set inside the sandbox only: `srt` starts `bash` outside it, and the run can write these files.
        inner = [f'BASH_ENV={temporary}/shell', f'ZDOTDIR={temporary}']
        version = probe(srt, ['--version'], {**env, **self.env})
        if version.returncode or version.stdout.decode().strip() != settings['version']:
            raise ValueError('srt changed')
        # A dry run tells a refused policy from a failed child: `srt` exits 1 for both.
        if probe(srt, [*options, *MARK, '/usr/bin/true'], {**env, **self.env}).returncode:
            raise ValueError('policy refused')
        self.prefix = [srt, *options, *MARK, *inner, *KEEP_EXIT]

    def close(self):
        try:
            if self.kept is not None:
                self.kept.close()
        except (OSError, ValueError, subprocess.SubprocessError):
            print('delegate_env: could not put back a file the run changed in its config folder', file=sys.stderr)
        if self.name is not None:
            remove_state(self.name)
        if self.lock is not None:
            os.close(self.lock)
        if self.temporary is not None:
            shutil.rmtree(self.temporary, ignore_errors=True)
        if self.receipt is not None:
            drop_receipt(self.receipt)
        self.name = self.lock = self.temporary = self.kept = self.receipt = None


def prepare(family, argv, env):
    """A `Run` to launch behind, or None when the sandbox is off or does not cover this run. A covered run that cannot
    be wrapped is refused: nothing here judges whether its command line would be safe without the sandbox. The confirmed
    desktop command keeps only the basic variables in `env`: a name approved for Antigravity could choose another
    program for it to start outside the sandbox."""
    settings = configuration()
    if settings is None:
        return None
    if desktop_command(family, argv, settings):
        try:
            home, root = dr.account_home(), dr.consent_root()
            if sys.platform not in PLATFORMS or root is None:
                raise ValueError('unsupported')
            try:
                worktree, _, common = checkout_dirs(os.getcwd())
                own = [worktree, common]
            except git_metadata.NoCheckout:
                own = []
            check_desktop(settings['desktop'], [*own, *every_writable(settings, home, root)], env.get('PATH', ''))
        except Exception as error:
            raise Unavailable(cause_of(error)) from None
        for name in set(env) - {*run_env.BASE_NAMES, 'FNL_METRICS'}:
            del env[name]
        return None
    if not covers(family, argv):
        return None
    if shutil.which(argv[0], path=env.get('PATH')) is None:
        raise ValueError('missing command')  # `srt` would report it as the child's own exit
    run = Run()
    try:
        run.start(family, argv, env, settings)
    except BaseException as error:
        run.close()
        if isinstance(error, Exception):
            raise Unavailable(cause_of(error)) from None
        raise
    return run
