"""The self-test before a wrapped Claude Code run (docs/specs/sandbox-reliability.md, part B).

One fixed prompt on the family's fast model shows whether an install can work inside the shared sandbox. After a login
error the same call runs once outside, where the program can renew its own login, then once more inside. Each run
gets a fresh check. Only the verdict is read from the output, and no output, prompt or path is stored or printed.
"""
from contextlib import ExitStack, closing, suppress
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
from pathlib import Path
import re
import select
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import time

import data_root as dr
import decision_matrix
import sandbox_policy

STATE = 'state/sandbox-self-test'
SECONDS = 60
LIMIT = 64 * 1024
LOGIN, OTHER = 'login blocked in the sandbox', 'self-test failed in the sandbox'  # causes of `sandbox_policy.CAUSES`
PROMPT = 'Reply with OK.'
VERSION = re.compile(r'^([0-9]+(?:\.[0-9]+){1,3}[A-Za-z0-9.+-]{0,40})(?: \(Claude Code\))?\s*$', re.M)
LOGIN_ERROR = re.compile(r'API Error: 401\b|authentication_error|OAuth (?:access )?token|failed to authenticate|'
                         r'invalid authentication credentials|not logged in|login expired|run /login', re.I)


def arguments():
    """No tools, MCP servers, skills, hooks or saved session. The model is the alias of the family's fast tier, which
    an install behind a gateway maps to a model it has. `--tools=` is one word, so no launcher can drop an empty one."""
    family = decision_matrix.FAM['claude']
    fast = next(name for name in family['ladder'] if family['models'][name]['tier'] == 'fast')
    return ['-p', PROMPT, '--model', re.fullmatch(family['id'], fast)[1], '--output-format', 'json', '--max-turns', '1',
            '--no-session-persistence', '--tools=', '--strict-mcp-config', '--disable-slash-commands',
            '--settings', '{"sandbox":{"enabled":false},"disableAllHooks":true}']


def launch_words(argv):
    """The words that start the run's own program, without a timer before it or its arguments."""
    command = sandbox_policy.agent_command(argv)
    for index, word in enumerate(argv):
        if Path(word).name == 'zsh' and argv[index + 1:index + 2] == ['-ic']:
            return argv[index:index + 4]  # a shell function: `zsh -ic '<name> "$@"' <name>`
        if command and argv[index:index + len(command)] == command:
            return [word]
    raise ValueError('unknown command')


def exited(pid, deadline):
    """Whether this child ends before the deadline. It stays unreaped, so its id cannot pass to another process."""
    if hasattr(select, 'kqueue'):  # macOS, where `os.waitid` needs Python 3.13
        with closing(select.kqueue()) as queue:
            watch = select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT)
            try:
                return bool(queue.control([watch], 1, max(0, deadline - time.monotonic())))
            except ProcessLookupError:  # it has already ended
                return True
    while os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None:
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)
    return True


def output(argv, env, cwd, *, deadline=None):
    """What one bounded call prints, or None when it does not start or finish or prints over the limit; its process
    group ends with it, also when only the group's leader has exited."""
    limit = time.monotonic() + SECONDS
    deadline = limit if deadline is None else min(limit, deadline)
    if deadline <= time.monotonic():
        return None
    try:
        child = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    found = bytearray()
    try:
        with selectors.DefaultSelector() as ready:
            ready.register(child.stdout, selectors.EVENT_READ)
            while ready.select(max(0, deadline - time.monotonic())):
                chunk = os.read(child.stdout.fileno(), LIMIT + 1 - len(found))
                if not chunk:
                    return bytes(found) if exited(child.pid, deadline) else None
                found += chunk
                if len(found) > LIMIT:
                    return None
        return None
    finally:
        # Before the leader is reaped: afterwards its id may belong to another process.
        with suppress(OSError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        child.stdout.close()


def own_temporary(env):
    """An account-owned TMPDIR that other users cannot write, or the account's macOS temporary folder."""
    if folder := env.get('TMPDIR'):
        with suppress(OSError, RuntimeError, ValueError):
            path = Path(folder).resolve(strict=True)
            info = path.stat()
            if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022:
                return path
    folder = os.confstr(65537) if sys.platform == 'darwin' else None  # _CS_DARWIN_USER_TEMP_DIR
    if not folder:
        raise ValueError('no temporary folder of its own')
    return Path(folder).resolve()


def result(data, *, parse_float=float):
    """The final result, including when verbose JSON contains the preceding messages."""
    try:
        found = json.loads(data, parse_float=parse_float)
        if isinstance(found, list):
            found = next((row for row in reversed(found) if isinstance(row, dict) and row.get('type') == 'result'), None)
        return found if isinstance(found, dict) and found.get('type') == 'result' else {}
    except (ValueError, TypeError, RecursionError):
        return {}


def result_verdict(found):
    """None when the result has no error, else the cause: a login error or any other."""
    if found.get('is_error') is False:
        return None
    if found.get('is_error') is True:
        errors = (found.get('result'), found.get('errors'))
        if found.get('api_error_status') in (401, '401') or any(value and LOGIN_ERROR.search(str(value)) for value in errors):
            return LOGIN
    return OTHER


def verdict(data):
    return result_verdict(result(data))


def policy_digest(sandbox):
    """The policy without the paths of this run's checkout, temporary folder and receipt."""
    def shared(path):
        return not any(own in (Path(path), *Path(path).parents) for own in sandbox.own)
    body = {**sandbox.policy, 'filesystem': {name: sorted(filter(shared, paths))
                                             for name, paths in sandbox.policy['filesystem'].items()}}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def install_label(config):
    import quota_probe
    recorded = quota_probe.canonical_config(inventory=True).get('claude', {}).get('configs', {})
    return next((label for label, folder in recorded.items() if folder and Path(folder) == config), 'default')


def state_folder(stack, label, *, deadline=None):
    """The private state folder with this install's lock held. If unavailable, only the inside check can run."""
    try:
        folder = stack.enter_context(dr.data_folder(STATE, create=True, private=True))
        lock = os.open(label + '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)
        stack.callback(os.close, lock)
        if deadline is None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            while deadline > time.monotonic():
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    time.sleep(max(0, min(0.05, deadline - time.monotonic())))
            else:
                return None
        return folder
    except (OSError, ValueError):
        return None


def outside_call(sandbox, launch, command, outside, *, deadline=None):
    """Use the original install outside the sandbox, from a neutral account-owned directory."""
    try:
        # The one call outside the sandbox: never a program that an earlier wrapped run could have written.
        sandbox_policy.check_programs([launch[0], *filter(os.path.isabs, launch[1:])], sandbox.writable,
                                      outside.get('PATH', ''))
        neutral = own_temporary(outside) / ('fnl-self-test-' + os.urandom(12).hex())
        neutral.mkdir(mode=0o700)
    except (OSError, ValueError):
        return False, None
    try:
        if deadline is None:
            return True, output(command, outside, neutral)
        return True, output(command, outside, neutral, deadline=deadline)
    finally:
        with suppress(FileNotFoundError):
            shutil.rmtree(neutral)


def attempt(sandbox, launch, inside, outside, cwd, *, can_renew):
    """At most three calls; None for a pass, else the cause."""
    command = [*launch, *arguments()]
    cause = verdict(output([*sandbox.prefix, *command], inside, cwd))
    if cause != LOGIN or not can_renew:
        return cause
    called, _ = outside_call(sandbox, launch, command, outside)
    return verdict(output([*sandbox.prefix, *command], inside, cwd)) if called else LOGIN


def renew(sandbox, launch, outside, *, deadline):
    """Try the self-test's outside call once under the install lock after an expired run."""
    with ExitStack() as stack:
        if state_folder(stack, install_label(sandbox.config), deadline=deadline) is None:
            return False
        _, reply = outside_call(sandbox, launch, [*launch, *arguments()], outside, deadline=deadline)
        return verdict(reply) is None


def check(sandbox, launch, inside, outside):
    """Raise `sandbox_policy.Unavailable` with the cause unless this install works inside the sandbox. `launch` starts
    the program; `inside` and `outside` are the run's environment with and without the sandbox's own variables."""
    cwd = sandbox.temporary / 'self-test'
    cwd.mkdir(mode=0o700)
    found = VERSION.search((output([*sandbox.prefix, *launch, '--version'], inside, cwd) or b'').decode('utf-8', 'replace'))
    label = install_label(sandbox.config)
    with ExitStack() as stack:
        folder = state_folder(stack, label)
        cause = attempt(sandbox, launch, inside, outside, cwd, can_renew=folder is not None)
        if folder is not None:
            record = {'install': label, 'cli': found and found[1], 'srt': sandbox.version,
                      'policy': policy_digest(sandbox), 'time': int(time.time()), 'passed': cause is None}
            with suppress(OSError, ValueError):
                dr.atomic_write(folder, label + '.json', json.dumps(record).encode())
    if cause is not None:
        raise sandbox_policy.Unavailable(cause)
