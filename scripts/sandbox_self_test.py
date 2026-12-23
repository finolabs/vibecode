"""The self-test before a wrapped Claude Code run (docs/specs/sandbox-reliability.md, part B).

One fixed prompt on the family's fast model shows whether an install can work inside the shared sandbox. After a login
error the same call runs once outside, where the program can renew its own login, then once more inside. A pass counts
for four hours. Only the verdict is read from the output, and no output, prompt or path is stored or printed.
"""
from contextlib import ExitStack, suppress
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time

import data_root as dr
import decision_matrix
import sandbox_policy

STATE = 'state/sandbox-self-test'
SECONDS = 60
VALID = 4 * 3600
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


def output(argv, env, cwd):
    """What one bounded call prints, or None when it does not start or finish; its process group ends with it."""
    try:
        child = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    try:
        return child.communicate(timeout=SECONDS)[0]
    except subprocess.TimeoutExpired:
        return None
    finally:
        if child.poll() is None:
            with suppress(OSError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
        child.stdout.close()


def verdict(data):
    """None when the result has no error, else the cause: a login error or any other."""
    try:
        found = json.loads(data)
        if isinstance(found, list):  # the `verbose` setting prints every message
            found = [row for row in found if row.get('type') == 'result'][-1]
        if found['type'] == 'result' and found['is_error'] is False:
            return None
        text = json.dumps([found.get('result'), found.get('errors')], ensure_ascii=False)
        return LOGIN if found['is_error'] is True and LOGIN_ERROR.search(text) else OTHER
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        return OTHER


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


def state_folder(stack, label):
    """The private state folder with this install's lock held, so two starts at once make one check; None when it
    cannot be used, and then the check runs and nothing is stored."""
    try:
        folder = stack.enter_context(dr.data_folder(STATE, create=True, private=True))
        lock = os.open(label + '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)
        stack.callback(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        return folder
    except (OSError, ValueError):
        return None


def passed(folder, name, key):
    """Whether the stored record is a pass of exactly this install, versions and policy in the last four hours."""
    try:
        record = json.loads(dr.read_file(folder, name, 4096))
        when = record.pop('time')
        return record == {**key, 'passed': True} and type(when) is int and 0 <= time.time() - when < VALID
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return False


def attempt(sandbox, launch, inside, outside, cwd):
    """At most three calls; None for a pass, else the cause."""
    command = [*launch, *arguments()]
    cause = verdict(output([*sandbox.prefix, *command], inside, cwd))
    if cause != LOGIN:
        return cause
    try:
        # The one call outside the sandbox: never a program that an earlier wrapped run could have written.
        sandbox_policy.check_programs([launch[0], *filter(os.path.isabs, launch[1:])], sandbox.writable,
                                      outside.get('PATH', ''))
    except (OSError, ValueError):
        return LOGIN
    neutral = Path(outside.get('TMPDIR') or '/tmp').resolve() / ('fnl-self-test-' + os.urandom(12).hex())
    neutral.mkdir(mode=0o700)
    try:
        output(command, outside, neutral)  # no project settings load here
    finally:
        with suppress(FileNotFoundError):
            shutil.rmtree(neutral)
    return verdict(output([*sandbox.prefix, *command], inside, cwd))


def check(sandbox, launch, inside, outside):
    """Raise `sandbox_policy.Unavailable` with the cause unless this install works inside the sandbox. `launch` starts
    the program; `inside` and `outside` are the run's environment with and without the sandbox's own variables."""
    cwd = sandbox.temporary / 'self-test'
    cwd.mkdir(mode=0o700)
    found = VERSION.search((output([*sandbox.prefix, *launch, '--version'], inside, cwd) or b'').decode('utf-8', 'replace'))
    label = install_label(sandbox.config)
    with ExitStack() as stack:
        folder = state_folder(stack, label) if found else None  # without a version no result can be reused
        key = {'install': label, 'cli': found and found[1], 'srt': sandbox.version, 'policy': policy_digest(sandbox)}
        name = label + '.json'
        if folder is not None and passed(folder, name, key):
            return
        cause = attempt(sandbox, launch, inside, outside, cwd)
        if folder is not None:
            with suppress(OSError, ValueError):
                dr.atomic_write(folder, name, json.dumps({**key, 'time': int(time.time()), 'passed': cause is None}).encode())
    if cause is not None:
        raise sandbox_policy.Unavailable(cause)
