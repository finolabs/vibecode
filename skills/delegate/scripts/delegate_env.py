#!/usr/bin/env python3
"""Rule 2 dispatch wrapper. Canonical host config stores names and consent only.

A private `--brief-file` supplies the child's single `{brief}` argument. With `--save-log`, this wrapper opens
the ledger-named stdout and stderr files. Briefs travel in argv and the child's stdin is closed (`/dev/null`).
An Antigravity child can inherit regular-file stdin for the `agybird` runner's brief.

The dispatch id (argument or inherited FNL_DISPATCH_ID) must name an unused start for the launched agent, install and applicable model.
Every child gets that id in FNL_DISPATCH_ID and FNL_RUN_ROLE=worker, the worker-mode signal (docs/specs/worker-mode.md).
After the child exits, when FNL_DISPATCH_ID holds a valid dispatch id, it appends one `ended` line (id, time, exit
code, `hard_cap` or `load_guard`) to the dispatch ledger, then starts the detached shadow drain from a private copy
of its worker taken before the child started. Failures are silent.

With the opt-in shared sandbox on (`sandbox_policy.py`), a covered child runs inside `srt` or is refused, and a Claude
Code run also when its self-test there fails (`sandbox_self_test.py`). An argument that turns a host's own sandbox off
is refused for every run outside it. Inside it, a review run started without what it needs to post its own review is
refused before its log files exist.

A refusal after which the same id cannot start again (its log files exist, or the login or self-test check failed)
also gets an `ended` line, with exit 125 and a cause word that `ledger.py finish` uses
(docs/specs/ledger-evidence.md part B). Every other refusal leaves the id open for a corrected launch.
"""
import argparse
from contextlib import ExitStack, redirect_stderr, suppress
from decimal import Decimal, DecimalException
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import load_guard_config
from log_scan import FolderRefused
import run_env
import sandbox_policy
import sandbox_self_test
import settings as machine_settings
from quota_probe import ProgramRefused

REFUSED = 125

FAMILIES = ('claude', 'codex', 'antigravity', 'zcode')
DISPATCH_ID = re.compile(r'd[0-9]{8}-[0-9]{6}-[0-9a-f]{4}')  # the ids `ledger.py start` writes
RETRY_LINE = 'The earlier attempt was cut off. Continue the work from the files as they are.'


class Refused(ValueError):
    """A refusal this script raises itself; the message is a fixed text without any value from the run."""


class AttemptInterrupted(BaseException):
    """Unwind the process wait so the retry path can end the group and flush its log."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print('delegate_env: refused', file=sys.stderr)
        raise SystemExit(REFUSED)


def names_from_host(text, family):
    return parse_section(text, family)[0]


def parse_section(text, family):
    """(approved names, legacy Codex home row) for supplied legacy Markdown."""
    snap = machine_settings.Snapshot()
    snap.text = text
    return machine_settings.delegate_environment(family, snap)


def environment_options(family, source=None, host_text=None, config_dir=None, codex_home=None):
    names, legacy = (machine_settings.delegate_environment(family) if host_text is None
                     else parse_section(host_text, family))
    if family == 'codex' and codex_home is None and legacy:
        # Migration (review of PR 420): a `- codex: CODEX_HOME` row once passed the variable through unchecked. It now
        # selects the inherited folder through the checked folder form, as `--codex-home` does; other families ignore it.
        inherited = (os.environ if source is None else source).get('CODEX_HOME')
        if inherited:
            codex_home = inherited
    if config_dir is not None and family != 'claude':
        raise Refused('--claude-config-dir applies only to --family claude')
    if codex_home is not None and family != 'codex':
        raise Refused('--codex-home applies only to --family codex')
    explicit = {'CLAUDE_CONFIG_DIR': config_dir} if config_dir is not None else {}
    if codex_home is not None:
        explicit['CODEX_HOME'] = codex_home
    if family == 'claude':
        # A headless child is not a lease session: its coordinator keeps the lease and checks its work, so the afk stop
        # and permission hooks and the proof nudge stay off in it (owner decision, 19/11/2026); a Stop hook that fires
        # in a child spends an extra model turn and replaces the run's final report with its answer.
        explicit.update(FNL_AFK_STOP='off', FNL_AFK_PERMIT='off', FNL_PROOF_NUDGE='off')
    return names, explicit


def environment(family, source=None, host_text=None, config_dir=None, codex_home=None):
    names, explicit = environment_options(family, source, host_text, config_dir, codex_home)
    return run_env.environment(source, names, explicit)


def stdout_log_folder(log_scan):
    """The run-log folder (this checkout's, or the main checkout's) that holds the file stdout writes to, or None."""
    try:
        if not stat.S_ISREG(os.fstat(1).st_mode):
            return None
        if sys.platform == 'darwin':
            import fcntl
            path = fcntl.fcntl(1, fcntl.F_GETPATH, bytes(1024)).split(b'\0', 1)[0].decode()
        else:
            path = os.readlink('/proc/self/fd/1')
        parent = os.path.dirname(path)
        return next((root for root in log_scan.run_log_folders() if os.path.realpath(root) == parent), None)
    except Exception:
        return None


def prepare_logs():
    """Check the private log folder the shell opened for stdout, else this checkout's (created when absent)."""
    import log_scan
    with log_scan.folder_descriptor(stdout_log_folder(log_scan)):
        pass


def read_brief(path):
    """Open a private regular file once and read at most the brief limit plus one byte."""
    if not Path(path).is_absolute():
        raise Refused('--brief-file needs an absolute path')
    parent = os.path.dirname(path)
    if os.path.realpath(parent) != parent:
        try:
            sandbox_policy.steps(path)
        except ValueError:
            raise Refused('the brief file is behind a link to a place another user can write') from None
    import log_scan
    limit = 256 * 1024
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as source:
        info = log_scan.check_file(source.fileno())
        if info.st_mode & 0o022 or info.st_size > limit:
            raise Refused('the brief file must be at most 256 KiB and not writable by others')
        contents = source.read(limit + 1)
    if not contents or len(contents) > limit or b'\0' in contents:
        raise Refused('the brief file is empty, holds a NUL byte or is over 256 KiB')
    return contents.decode('utf-8')


def open_run_logs(family, ident, start, launch):
    import log_scan
    slug = start.get('slug')
    root = log_scan.main_run_log_folder()
    prepared = start.get('log_stem')
    if not isinstance(slug, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', slug) or prepared is None:
        raise Refused('--save-log needs a log prepared at the start, and this run has none; record it again with '
                      'ledger.py start --checkout <its checkout>, or launch without --save-log')
    if root is None or prepared != log_scan.run_log_folder_key(root):
        raise Refused('the log prepared for this run belongs to another checkout; launch from a checkout of the '
                      'repository the run was recorded for')
    stem = f'{ident}-{slug}'
    stdout = stem + ('.log' if family == 'codex' else '.json')
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with log_scan.folder_descriptor(root) as folder:
        output_fd = os.open(stdout, flags, 0o600, dir_fd=folder)
        try:
            error_fd = os.open(stem + '.err', flags, 0o600, dir_fd=folder)
        except OSError:
            os.close(output_fd)
            os.unlink(stdout, dir_fd=folder)
            raise
    errors = launch.enter_context(os.fdopen(error_fd, 'w', encoding='utf-8', buffering=1))
    launch.enter_context(redirect_stderr(errors))
    output = launch.enter_context(os.fdopen(output_fd, 'wb'))
    os.fchmod(errors.fileno(), 0o600)
    os.fchmod(output.fileno(), 0o600)
    return {'stdout': output, 'stderr': errors}


def stop_group(child, *, hard_cap, unreaped=False):
    """Keep the leader unreaped throughout the grace period so its group id cannot be reused."""
    try:
        if not unreaped and (child.poll() is not None or os.getpgid(child.pid) != child.pid):
            return False
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    except PermissionError:
        if unreaped and sandbox_self_test.exited(child.pid, time.monotonic()):
            return False  # macOS can refuse a group with only its exited leader left.
        raise
    time.sleep(10)
    if hard_cap:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            # macOS can refuse a group with only its exited leader left. No signals follow this poll.
            if child.poll() is None:
                raise
    else:
        with suppress(Exception):  # A failed load sample never authorizes escalation.
            from agent_processes import group_load
            if group_load(child.pid)[0] is not None:
                os.killpg(child.pid, signal.SIGKILL)
    return True


def watch_load(child, guard, deadline, *, preserve_pid=False):
    """Watch until exit or the cap. A failed load sample disables only the load guard."""
    import math
    limit = None
    if guard and signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL:
        with suppress(Exception):  # The independent deadline still applies without load readings.
            from agent_processes import group_load
            cores = os.cpu_count()
            if cores and cores > 0:
                configured, window = guard
                limit = 4 * cores if configured is None else configured
    above_since = None
    while not (sandbox_self_test.exited(child.pid, time.monotonic()) if preserve_pid else child.poll() is not None):
        now = time.monotonic()
        if deadline is not None and now >= deadline:
            return 'hard_cap' if stop_group(child, hard_cap=True) else None
        if limit is not None:
            try:
                load = os.getloadavg()[0]
                if not math.isfinite(load) or load < 0:
                    limit = None
                elif load <= limit:
                    above_since = None
                elif above_since is None:
                    above_since = now
                elif now - above_since >= window:
                    own, other = group_load(child.pid)
                    if own is not None and own > other and stop_group(child, hard_cap=False):
                        return 'load_guard'
            except Exception:
                limit = None
        wake = now + 15 if limit is not None else deadline
        if wake is None:
            break
        if deadline is not None:
            wake = min(wake, deadline)
        if preserve_pid:
            if sandbox_self_test.exited(child.pid, wake):
                break
            continue
        try:
            child.wait(timeout=max(0, wake - time.monotonic()))
            break
        except subprocess.TimeoutExpired:
            continue
    return None


def check_dispatch_program(family, argv):
    """Check the actual launch word, never a program nested in another launcher's arguments."""
    if family == 'zcode':
        program = Path(argv[0])
        if not program.is_absolute() or not program.is_file() or not os.access(program, os.X_OK):
            raise Refused('the ZCode command must start with the absolute path of an executable file')
        text = dr.read_data('host.md').decode()
        _, rows = load_guard_config.heavy_jobs(text, '## ZCode')
        paths = [row[len('- Executable: '):] for row in rows.values() if row.startswith('- Executable: ')]
        if len(paths) != 1 or not Path(paths[0]).is_absolute() or argv[0] != paths[0]:
            raise Refused('the ZCode program is not the one recorded in the host config')
        return None
    from quota_probe import checked_program
    name = 'agy' if family == 'antigravity' else family
    if Path(argv[0]).name != name:
        raise Refused('the child command must start with the family program found on PATH')
    found, launch = checked_program(name)
    if argv[0] not in (name, found):
        raise Refused('the child command must start with the family program found on PATH')
    return found, launch


class RouteRefused(ValueError):
    """The command does not match an open routed dispatch."""


class EffortRefused(RouteRefused):
    """The transport or command cannot run the selected review effort."""


class ReviewRefused(ValueError):
    """A review run in the shared sandbox lacks what it needs to post; the message is a fixed text."""


def review_posting_gap(family, argv):
    """What a review run in the shared sandbox must change to post its own review, as a fixed text, or None. The
    sandbox is the boundary there, so a host's own prompts or sandbox would only stop the post."""
    settings = sandbox_policy.configuration()
    if (settings is None or sandbox_policy.desktop_command(family, argv, settings)
            or not sandbox_policy.covers(family, argv)):
        return None
    command = sandbox_policy.agent_command(argv)
    if family == 'antigravity':
        if '--dangerously-skip-permissions' not in command:
            return 'add --dangerously-skip-permissions'
        if not any(terminal_sandbox_off(value) for value in sandbox_policy.values(command, *sandbox_policy.SETTINGS_NAMES)):
            return 'add --settings with enableTerminalSandbox: false'
    elif family == 'codex':
        if '--dangerously-bypass-approvals-and-sandbox' not in command:
            return 'add --dangerously-bypass-approvals-and-sandbox'
    elif family == 'claude':
        if 'plan' in sandbox_policy.values(command, '--permission-mode'):
            return 'remove --permission-mode plan'
        tools = allowed_tools(command)
        if tools is not None and not re.search(r'(?:^|[\s,])Bash(?:$|[\s,(])', tools):
            return 'add Bash in --allowedTools'
    return None


def terminal_sandbox_off(value):
    """Whether an Antigravity `--settings` value (inline JSON or a file) turns its terminal sandbox off."""
    try:
        text = value if value.lstrip().startswith('{') else sandbox_policy.settings_file(value).decode()
        return json.loads(text).get('enableTerminalSandbox') is False
    except (OSError, ValueError, AttributeError, RecursionError):
        return False


def allowed_tools(command):
    """Every tool the Claude command allows, as one text; None when it gives no such option. The option takes all the
    words up to the next option."""
    names, found, taking = ('--allowedTools', '--allowed-tools'), None, False
    for word in command:
        name, joined, value = word.partition('=')
        if word.startswith('-'):
            taking = name in names
            if taking:
                found = [*(found or []), *([value] if joined else [])]
        elif taking:
            found.append(word)
    return None if found is None else ' '.join(found)


def launch_install(family, program, folder):
    """Resolve a folder to the default or one named install. Any shim must agree with it."""
    if folder is None:
        return family if family == 'antigravity' else program
    if family not in ('claude', 'codex'):
        raise RouteRefused()
    if Path(folder) == dr.account_home() / sandbox_policy.DEFAULT_FOLDER[family]:
        if program != family:
            raise RouteRefused()
        return family
    from quota_probe import canonical_config, install_folder
    entry = canonical_config(inventory=True, strict=True).get(family, {})
    labels = [label for label, path in entry.get('configs', {}).items() if path == folder]
    if len(labels) != 1:
        raise RouteRefused()
    label = labels[0]
    if label == 'default' or (family == 'claude' and label == 'claude') or install_folder(family, entry, label) != folder:
        raise RouteRefused()
    # Claude accepts a short label or the full shim name. A prefixed label can mean two
    # installs, so use the assignment matrix to distinguish them or refuse the folder form.
    install = family + label
    if family == 'claude' and label.startswith('claude'):
        import assignments
        from review_config import usable
        from review_limits import routing_host_text
        matrix = assignments.parse(routing_host_text())
        matches = {label, family + label}.intersection(matrix.agents)
        if not usable(matrix) or len(matches) != 1:
            raise RouteRefused()
        install = matches.pop()
    from run_choice import install_labels
    if program not in (family, install) or len(set(install_labels(install)).intersection(entry['configs'])) != 1:
        raise RouteRefused()
    return install


def review_effort(family, command, model, effort):
    """Can this headless command run the effort recorded for the selected review cell?"""
    if '--' in command:
        command = command[:command.index('--')]
    if family == 'claude':
        return effort in ('low', 'medium', 'high', 'xhigh', 'max') and sandbox_policy.values(
            command, '--effort') == [effort]
    if family == 'codex':
        settings = sandbox_policy.values(command, '-c', '--config')
        settings.extend(word[2:] for word in command if word.startswith('-c') and not word.startswith('--')
                        and len(word) > 2)
        values = []
        for setting in settings:
            key, sep, value = setting.partition('=')
            if key.strip().strip('"\'') == 'model_reasoning_effort':
                values.append(value.strip() if sep else '')
        return effort in ('low', 'medium', 'high', 'xhigh', 'max') and len(values) == 1 and values[0] in (
            effort, f'"{effort}"', f"'{effort}'")
    if family == 'antigravity':
        # Desktop cannot select a review model or effort. Named CLI models encode effort in their id.
        from decision_matrix import FAM, SUFFIX
        suffix = SUFFIX.search(model)
        if suffix:
            return suffix[1] == effort
        return (effort == 'planner' and FAM[family]['models'].get(model, {}).get('orchestrator')) or (
            effort == 'none' and model == 'default')
    return family == 'zcode' and effort == 'none'


def validate_dispatch(family, argv, folder, launch, ident):
    """Return the dispatch reservation and its start after matching agent, install and model."""
    command = sandbox_policy.agent_command(argv)
    names = [Path(item).name for item in command[:2]]
    program = names[0] if names else ''
    runner = names[1] if len(names) > 1 and program == 'node' else program
    if runner in ('agy', 'agybird.mjs', 'desktop.mjs'):
        actual = 'antigravity'
    else:
        actual = next((name for name in ('claude', 'codex', 'zcode')
                       if re.fullmatch(name + r'[a-z0-9]*', program)), None)
    if actual != family:
        raise RouteRefused()

    if not DISPATCH_ID.fullmatch(ident):
        raise RouteRefused()
    try:
        from review_route import ledger_records
    except Exception:
        raise RouteRefused() from None
    try:
        # Reserve the id before reading its history. A concurrent wrapper either sees this
        # directory or acquires it after the first wrapper records the child's exit.
        parent = launch.enter_context(dr.data_folder('state/dispatch-launch', create=True, private=True))
        os.mkdir(ident, 0o700, dir_fd=parent)
        release = launch.enter_context(ExitStack())
        release.callback(os.rmdir, ident, dir_fd=parent)
        matching = [record for record in ledger_records() if record.get('id') == ident]
        install = launch_install(family, program, folder)
    except (ImportError, OSError, ValueError):
        raise RouteRefused() from None
    starts = [record for record in matching if record.get('event') == 'start']
    if (len(starts) != 1 or any(record.get('event') in ('ended', 'finish') for record in matching)
            or starts[0].get('agent') != actual or starts[0].get('install', actual) != install):
        raise RouteRefused()

    start = starts[0]
    model = start.get('model')
    query = start.get('pick_query') or {}
    if start.get('kind') == 'review' and (query.get('nearest_level') or 'selected_effort' in query):
        effort = query.get('selected_effort')
        if not isinstance(model, str) or effort != start.get('effort') or not review_effort(family, command, model, effort):
            raise EffortRefused()
    if family == 'zcode':
        return release, start  # Its install selects the model.
    flags = ('--model',) if family == 'antigravity' else ('-m', '--model')
    models = sandbox_policy.values(command, *flags)
    if starts[0].get('gateway') is True and len(models) == 1:
        # A gateway start records its opaque key (decision-matrix spec part E9), never the raw argv id.
        models = [f"gw-{install}-{hashlib.sha256(models[0].encode()).hexdigest()[:12]}"]
    desktop = family == 'antigravity' and (runner == 'desktop.mjs' or (
        runner == 'agybird.mjs' and sandbox_policy.values(command, '--via') == ['desktop']))
    if desktop:
        if model != 'app' or models:
            raise RouteRefused()
    elif not isinstance(model, str) or not model or model == 'app' or models != [model]:
        raise RouteRefused()
    return release, start


# Claude options whose next word is their value, and flags without one (docs/specs/run-names.md part B). Any other
# option means the arguments cannot be read with certainty, and the run name is left alone.
CLAUDE_VALUED = {'--model', '--effort', '--output-format', '--input-format', '--max-turns', '--max-budget-usd',
                 '--allowedTools', '--allowed-tools', '--disallowedTools', '--disallowed-tools', '--permission-mode',
                 '--settings', '--setting-sources', '--append-system-prompt', '--system-prompt', '--fallback-model',
                 '--add-dir', '--mcp-config', '--json-schema', '--session-id', '--agent', '--agents', '--plugin-dir',
                 '--debug-file', '-n', '--name'}
CLAUDE_FLAGS = {'-p', '--print', '--verbose', '--dangerously-skip-permissions', '--no-session-persistence',
                '--strict-mcp-config', '--include-partial-messages', '--bare', '--disable-slash-commands',
                '--exclude-dynamic-system-prompt-sections'}
NAME_REFUSED = 64


class NameRefused(ValueError):
    """The child already carries a run name that differs from its ledger label."""


def claude_arguments_start(argv):
    """The index in argv where the Claude arguments begin, or None for a launch form part B does not cover."""
    import assignments
    from review_limits import routing_host_text

    def declared():
        return {name for name in assignments.parse(routing_host_text()).agents if re.fullmatch(r'claude[a-z0-9]+', name)}

    index = 0
    while index < len(argv):  # the legacy timers `agent_command` also passes
        name = Path(argv[index]).name
        if name == 'perl' and argv[index + 1:index + 2] == ['-e']:
            index += 3
        elif name in ('timeout', 'gtimeout'):
            index += 1
            while index < len(argv) and argv[index].startswith('-'):
                index += 2 if argv[index] in ('-k', '-s', '--kill-after', '--signal') else 1
            index += 1
        else:
            break
    if index >= len(argv):
        return None
    name = Path(argv[index]).name
    if name == 'claude':
        return index + 1
    if name == 'zsh' and Path(argv[index]).is_absolute() and argv[index + 1:index + 2] == ['-ic'] and index + 3 < len(argv):
        function = argv[index + 3]
        if argv[index + 2] == f'{function} "$@"' and function in declared():
            return index + 4
        return None
    if re.fullmatch(r'claude[a-z0-9]+', name) and name in declared():
        return index + 1
    return None


def run_name_argv(family, argv, ident):
    """argv with `-n <label>` added when part B applies; the same argv when it does not; NameRefused for a name that
    differs from the label. Every error leaves the argv as it was."""
    try:
        if family != 'claude' or not DISPATCH_ID.fullmatch(ident or ''):
            return argv
        from review_route import ledger_records
        from run_names import run_label
        matching = [record for record in ledger_records() if record.get('id') == ident]
        starts = [record for record in matching if record.get('event') == 'start']
        if len(starts) != 1 or any(record.get('event') in ('ended', 'finish') for record in matching):
            return argv
        start = starts[0]
        if not all(isinstance(start.get(key), str) for key in ('agent', 'model', 'project', 'task')):
            return argv
        label = run_label(start['agent'], start['model'], start['project'], start['task'], start.get('install'),
                          gateway=start.get('gateway') is True)
        begin = claude_arguments_start(argv)
        if begin is None:
            return argv
        words = argv[begin:argv.index('--', begin)] if '--' in argv[begin:] else argv[begin:]
        names, printing, positional, index = [], False, 0, 0
        while index < len(words):
            word = words[index]
            option, equals, value = word.partition('=')
            if equals and option.startswith('--') and option in CLAUDE_VALUED:
                if option == '--name':  # read first: its value may hold white space
                    names.append(value)
            elif not word.startswith('-'):
                positional += 1  # the prompt; one that starts with `-` is an unknown option below
            elif word in CLAUDE_VALUED:
                if index + 1 >= len(words):
                    return argv
                if word in ('-n', '--name'):
                    names.append(words[index + 1])
                index += 1
            elif word in CLAUDE_FLAGS:
                printing = printing or word in ('-p', '--print')
            else:
                return argv
            index += 1
        if not printing or positional > 1:
            return argv
        if not names:
            return [*argv[:begin], '-n', label, *argv[begin:]]
        if all(name == label for name in names):
            return argv
        raise NameRefused()
    except NameRefused:
        raise
    except Exception:
        return argv


def claude_retry_options(argv, brief):
    """Locate the brief and spending limit only in a Claude print command that requests JSON."""
    index = claude_arguments_start(argv)
    if index is None:
        return None
    prompts, budgets, formats = [], [], []
    printing, positional_only = False, False
    while index < len(argv):
        word = argv[index]
        option, equals, value = word.partition('=')
        if positional_only or word is brief or not word.startswith('-'):
            prompts.append(index)
        elif word == '--':
            positional_only = True
        elif option in CLAUDE_VALUED or option == '--resume':
            if not equals:
                index += 1
                if index == len(argv):
                    return None
                value = argv[index]
            if option == '--max-budget-usd':
                budgets.append((index, value, equals))
            elif option == '--output-format':
                formats.append(value)
        elif word in CLAUDE_FLAGS or word == '--continue':
            printing = printing or word in ('-p', '--print')
        else:
            return None
        index += 1
    if printing and formats == ['json'] and len(prompts) == 1 and len(budgets) <= 1:
        return prompts[0], budgets[0] if budgets else None
    return None


def retry_command(argv, options, result):
    """Re-use the exact command with the continuation line and only the unspent part of its budget."""
    if sandbox_self_test.result_verdict(result) != sandbox_self_test.LOGIN:
        return None
    prompt, budget = options
    retry = list(argv)
    if budget is not None:
        index, value, equals = budget
        cost = result.get('total_cost_usd')
        if type(cost) not in (int, Decimal):
            return None
        try:
            remaining = Decimal(value) - cost
            if not remaining.is_finite() or not 0 < float(remaining) < float('inf') or cost < 0:
                return None
        except DecimalException:
            return None
        retry[index] = ('--max-budget-usd=' if equals else '') + str(remaining)
    retry[prompt] += '\n' + RETRY_LINE
    return retry


# The checks whose documented fix is to finish the run, and the sandbox refusals a corrected launch fixes: the latter
# say nothing about the install, so they never read as a sandbox block.
FINAL_CAUSES = {'login blocked in the sandbox': 'login', 'self-test failed in the sandbox': 'sandbox'}
LAUNCH_CAUSES = ('another checkout', 'no checkout', 'missing Git folder', 'missing command', 'output outside sandbox',
                 'nested sandbox')


def refusal_cause(error):
    """(the ledger's cause word for a refusal, whether it ends the run even before the log files exist)."""
    if not isinstance(error, sandbox_policy.Unavailable):
        return 'launch', False
    if error.cause in FINAL_CAUSES:
        return FINAL_CAUSES[error.cause], True
    return ('launch' if error.cause in LAUNCH_CAUSES else 'sandbox'), False


def record_ended(code, ident, cause=None):
    """Append `{"event": "ended", "id", "ts", "exit"}` for the validated dispatch, with the cause word of a refusal
    by this script; silent on any failure.

    Writes nothing for a missing or malformed id, an unresolved data root or a ledger that does not exist yet, and
    never records command text, output or paths."""
    try:
        if not DISPATCH_ID.fullmatch(ident) or (type(code) is not int and code not in ('load_guard', 'hard_cap')):
            return False
        root = dr.consent_root()
        if root is None:
            return False
        os.lstat(root / 'ledger.jsonl')  # never creates a ledger: its start line wrote it
        from datetime import datetime, timezone
        import away_lease  # the plugin's safe ledger append: no-follow, owner-checked, one appended line
        away_lease.append_ledger({'event': 'ended', 'id': ident,
                                  'ts': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'exit': code,
                                  **({'cause': cause} if cause is not None else {})})
    except Exception:
        return False
    try:
        from auto_gate import close_run
        close_run(ident)
    except Exception:
        pass  # the child's exit and the existing ended line still stand
    return True


def stage_event_drain(sandbox=None):
    """Before the child starts: copy the drain worker's folder (the worker, every module beside it that it may import
    and its data file) into a new owner-only `drain-<random>` folder in the data root's private `state`, which no grant
    of a run covers. The drain runs only from that copy, so it never executes a file the child could have written
    (`docs/specs/advisor-goal-and-verify.md` I.8). With the shared sandbox, a copy inside any folder the run's actual
    policy lets it write (compared by file identity) is dropped. Returns the copy's worker path, or None: no drain."""
    staged = None
    try:
        script = Path(__file__).resolve().with_name('event_drain.py')
        if not script.is_file():  # The repository's scripts/ copy uses the skill's worker.
            script = script.parent.parent / 'skills/delegate/scripts/event_drain.py'
        source = script.resolve().parent
        root = dr.consent_root()
        if root is None:
            return None
        name = 'drain-' + secrets.token_hex(8)
        with dr.data_folder('state', create=True, private=True) as state:
            os.mkdir(name, 0o700, dir_fd=state)
            staged = root / 'state' / name / 'event_drain.py'
            with dr.descend(state, name, private=True) as copy:
                for entry in os.scandir(source):
                    if entry.is_file(follow_symlinks=False) and entry.name.endswith(('.py', '.json')):
                        data = Path(entry.path).read_bytes()
                        fd = os.open(entry.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                                     dir_fd=copy)
                        with os.fdopen(fd, 'wb') as out:
                            out.write(data)
        if sandbox is not None and any(sandbox_policy.inside(staged.parent, folder)
                                       for folder in sandbox.policy['filesystem']['allowWrite']):
            raise ValueError('copy inside a writable grant')
        return staged
    except Exception:  # Shadow work must never change the wrapper result.
        remove_staged_drain(staged)
        return None


def remove_staged_drain(staged):
    if staged is not None:
        shutil.rmtree(staged.parent, ignore_errors=True)


def start_event_drain(ident, script):
    """Start the detached drain from the private copy `stage_event_drain` made; True once it started."""
    with suppress(Exception):  # Shadow work must never change the wrapper result.
        if script is None:
            return False
        subprocess.Popen([sys.executable, '-I', str(script), ident], env={}, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    return False


def stdin_is_file():
    try:
        return stat.S_ISREG(os.fstat(0).st_mode)
    except OSError:
        return False


def check_wrapped_codex(argv, policy):
    """Reject explicit nesting and last-message paths outside the generated directory grants."""
    command = sandbox_policy.agent_command(argv)
    if '--dangerously-bypass-approvals-and-sandbox' not in command and any(
            mode in ('read-only', 'workspace-write')
            for mode in sandbox_policy.values(command, '-s', '--sandbox', joined_short=True)):
        raise sandbox_policy.Unavailable('nested sandbox')
    writable = policy['filesystem']['allowWrite']
    for output in sandbox_policy.values(command, '-o', '--output-last-message', joined_short=True):
        parent = Path(os.path.realpath(output)).parent
        if output and not any(sandbox_policy.inside(parent, folder) and not Path(folder).is_file()
                              for folder in writable):
            raise sandbox_policy.Unavailable('output outside sandbox')


def main():
    from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
    refuse_in_worker_mode()
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--dispatch-id')
    parser.add_argument('--hard-cap-minutes')
    parser.add_argument('--family', required=True, choices=FAMILIES)
    parser.add_argument('--claude-config-dir')
    parser.add_argument('--codex-home')
    parser.add_argument('--brief-file')
    parser.add_argument('--save-log', action='store_true')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    argv = args.command[1:] if args.command[:1] == ['--'] else args.command
    sandbox, copies, drain = None, [], None
    launch = ExitStack()
    route, child_logs, launched = None, {}, False

    def refused(error):
        """Record why this script refused a validated run whose id cannot start again."""
        word, final = refusal_cause(error)
        if route is not None and not launched and (final or child_logs):
            record_ended(REFUSED, ident, word)

    try:
        if not argv:
            raise Refused('no child command after --')
        if args.dispatch_id is not None or args.hard_cap_minutes is not None or args.brief_file is not None or args.save_log:
            family = ('--family', args.family)
            cap = ('--hard-cap-minutes', args.hard_cap_minutes)
            options = [family, ('--dispatch-id', args.dispatch_id), cap,
                       ('--claude-config-dir', args.claude_config_dir), ('--codex-home', args.codex_home),
                       ('--brief-file', args.brief_file)]
            if args.dispatch_id is None and sys.argv[1:2] == ['--hard-cap-minutes']:
                # Older capped launches carry the id in the environment and put the cap first.
                options[:3] = [cap, family]
            expected = [word for option, value in options if value is not None for word in (option, value)]
            if args.save_log:
                expected.append('--save-log')
            if sys.argv[1:] != [*expected, '--', *argv]:
                print('delegate_env: refused: invalid wrapper argument order or format', file=sys.stderr)
                return REFUSED
            if args.dispatch_id is not None:
                if '--' in argv:
                    print('delegate_env: refused: extra -- inside the child command', file=sys.stderr)
                    return REFUSED
                reserved = {option for option, _ in options[:-1]}
                if args.brief_file is not None or args.save_log:
                    reserved.update(('--brief-file', '--save-log'))
                if any(word.partition('=')[0] in reserved for word in argv):
                    raise Refused('a wrapper option is repeated inside the child command')
        brief = None
        if args.brief_file is not None:
            if argv[0] == '{brief}' or argv.count('{brief}') != 1:
                raise Refused('with --brief-file, the child command needs exactly one {brief} argument after '
                              'the program')
            brief = read_brief(args.brief_file)
        program = None
        ident = os.environ.get('FNL_DISPATCH_ID')
        if args.dispatch_id is not None:
            if not DISPATCH_ID.fullmatch(args.dispatch_id):
                raise Refused('--dispatch-id is not an id that ledger.py start writes')
            if ident is not None and ident != args.dispatch_id:
                raise Refused('--dispatch-id differs from the inherited FNL_DISPATCH_ID')
            ident = args.dispatch_id
        if args.dispatch_id is not None or brief is not None:
            program = check_dispatch_program(args.family, argv)
            if program is not None:
                argv[0] = program[0]
        posting = list(argv)  # without the brief's text, which must never count as an option
        if brief is not None:
            argv[argv.index('{brief}')] = brief
        cap = None
        if args.hard_cap_minutes is not None:
            if not re.fullmatch(r'[0-9]+', args.hard_cap_minutes):
                raise Refused('--hard-cap-minutes takes a whole number from 1 to 1440')
            cap = int(args.hard_cap_minutes)
            if not 1 <= cap <= 1440:
                raise Refused('--hard-cap-minutes takes a whole number from 1 to 1440')
            if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
                raise Refused('--hard-cap-minutes cannot supervise the run while SIGCHLD is ignored or handled')
        names, explicit = environment_options(args.family, config_dir=args.claude_config_dir, codex_home=args.codex_home)
        folder = explicit.get('CODEX_HOME', explicit.get('CLAUDE_CONFIG_DIR'))
        route = validate_dispatch(args.family, argv, folder, launch, ident or '')
        if route[1].get('kind') == 'review' and (gap := review_posting_gap(args.family, posting)):
            raise ReviewRefused(gap)  # before the log files, so the same id can start again
        if args.save_log:
            child_logs = open_run_logs(args.family, ident, route[1], launch)
        argv = run_name_argv(args.family, argv, ident)
        retry_options = None
        env = run_env.environment(names=names, explicit=explicit)
        # Worker mode (docs/specs/worker-mode.md): every child carries its validated id and the fixed role marker.
        if ident:
            env['FNL_DISPATCH_ID'] = ident
        env['FNL_RUN_ROLE'] = 'worker'
        if not args.save_log:
            prepare_logs()
        sandbox = sandbox_policy.prepare(args.family, argv, env)
        if sandbox is not None:
            if args.family == 'codex':
                check_wrapped_codex(argv, sandbox.policy)
            outside = dict(env)
            env.update(sandbox.env)
            if args.family == 'claude':
                claude_launch = program[1] if program is not None else sandbox_self_test.launch_words(argv)
                claude_install = sandbox_self_test.check(sandbox, claude_launch, env, outside)
                retry_options = claude_retry_options(argv, brief)
        else:
            argv, copies = sandbox_policy.pin_settings(args.family, argv)
            if sandbox_policy.bypasses(args.family, argv):
                raise Refused('outside the shared sandbox, the command must not turn a host sandbox off or carry '
                              'settings that cannot be read')
        # A piped stdin that never closes makes `codex exec` wait for EOF forever; a file always ends.
        stdin = None if args.family == 'antigravity' and stdin_is_file() else subprocess.DEVNULL
        if ident:
            drain = stage_event_drain(sandbox)  # before the child starts, so it holds nothing the child wrote
        guard = load_guard_config.configuration()
        if sandbox is not None:
            print('delegate_env: the shared sandbox denies writes to project settings such as .agents/ '
                  'and to .git/config. Route project settings edits and worktree creation to the coordinator or a run outside the '
                  'shared sandbox.', file=sys.stderr, flush=True)
        deadline = None
        interrupted = None
        watching = False

        def interrupt(signum, _frame):
            nonlocal interrupted
            if interrupted is None:
                interrupted = signum
                if watching:
                    raise AttemptInterrupted

        def run_attempt(command, logs, *, before_reap=None):
            nonlocal launched, deadline, watching
            if interrupted is not None:
                return None
            if program is not None:
                command = [*program[1], *command[1:]]
            if sandbox is not None:
                command = [*sandbox.prefix, *command]
            try:
                if guard is None and cap is None and retry_options is None:
                    status = subprocess.call(command, env=env, stdin=stdin, **logs)
                    launched = True
                    return status, None
                child = subprocess.Popen(command, env=env, stdin=stdin, start_new_session=True, **logs)
            except OSError:
                if launched:  # a retry that could not start leaves the first attempt as the final one
                    return None
                raise
            if not launched and cap is not None:
                deadline = time.monotonic() + cap * 60
            launched = True
            awake = None
            if cap is not None and sys.platform == 'darwin':
                with suppress(Exception):  # Sleep prevention is optional.
                    awake = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(child.pid)],
                                             env=run_env.environment(source={}), stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                preserve_pid = before_reap is not None and signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL
                try:
                    watching = retry_options is not None
                    if interrupted is not None:
                        raise AttemptInterrupted
                    if preserve_pid:
                        stopped = watch_load(child, guard, deadline, preserve_pid=True)
                        if stopped is None and child.returncode is None:
                            sandbox_self_test.exited(child.pid, None)
                            before_reap(child)
                    else:
                        stopped = watch_load(child, guard, deadline)
                    return child.wait(), stopped
                finally:
                    watching = False
            except AttemptInterrupted:
                if child.returncode is None:
                    stop_group(child, hard_cap=True, unreaped=preserve_pid)
                child.wait()
                return 128 + interrupted, None
            finally:
                if awake is not None:
                    with suppress(OSError, subprocess.SubprocessError):
                        awake.kill()
                        awake.wait()
        if retry_options is None:
            code, stopped = run_attempt(argv, child_logs)
        else:
            import log_scan
            output = child_logs.get('stdout') or sys.stdout.buffer
            retry = None
            capture = sandbox.temporary / ('claude-result-' + secrets.token_hex(8))
            flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW

            def prepare_retry(child):
                nonlocal retry
                first.seek(0)
                raw = first.read(log_scan.sp.MAX_BYTES + 1)
                if len(raw) > log_scan.sp.MAX_BYTES:
                    return
                with suppress(DecimalException):
                    retry = retry_command(argv, retry_options, sandbox_self_test.result(raw, parse_float=Decimal))
                if retry is None or (deadline is not None and time.monotonic() >= deadline):
                    return
                # Pin the group id using the exited leader until the last signal is sent.
                from agent_processes import group_load
                with suppress(Exception):  # If sampling fails, still end the group.
                    if group_load(child.pid)[0] is None:
                        return
                stop_group(child, hard_cap=True, unreaped=True)

            with ExitStack() as handlers, os.fdopen(os.open(capture, flags, 0o600), 'w+b') as first:
                capture.unlink()  # only the open descriptor holds attempt output
                for signum in (signal.SIGTERM, signal.SIGHUP):
                    handlers.callback(signal.signal, signum, signal.signal(signum, interrupt))
                try:
                    code, stopped = run_attempt(argv, {**child_logs, 'stdout': first},
                                                before_reap=prepare_retry) or (128 + interrupted, None)
                finally:
                    first.seek(0)
                    shutil.copyfileobj(first, output)
                    output.flush()
                if (retry is not None and stopped is None and 0 <= code < 128 and interrupted is None
                        and (deadline is None or time.monotonic() < deadline)
                        and sandbox_self_test.renew(sandbox, claude_launch, outside, label=claude_install, deadline=deadline)
                        and (deadline is None or time.monotonic() < deadline)):
                    first.seek(0)
                    first.truncate()
                    final = run_attempt(retry, {**child_logs, 'stdout': first})
                    if final is not None:
                        code, stopped = final
                        output.write(log_scan.CLAUDE_RETRY_BOUNDARY.encode())
                        first.seek(0)
                        shutil.copyfileobj(first, output)
                        output.flush()
                if interrupted is not None:
                    code, stopped = 128 + interrupted, None
        if sandbox is not None and code < 0:
            code = 128 - code  # a signal that ended `srt` itself reads like one that ended the agent
        if ident and record_ended(stopped or code, ident):
            if start_event_drain(ident, drain) is True:
                drain = None  # the worker removes its own copy when it ends
        else:
            route[0].pop_all()  # keep the reservation when the ledger cannot record the exit
        if stopped:
            return 124 if stopped == 'hard_cap' else 1
        return code if 0 <= code <= 255 and code != REFUSED else 1
    except NameRefused as error:
        refused(error)
        print('delegate_env: refused: the run name differs from the ledger label', file=sys.stderr)
        return NAME_REFUSED
    except EffortRefused:
        print('delegate_env: refused: the command must honor the selected review effort', file=sys.stderr)
        return REFUSED
    except ReviewRefused as refusal:
        print(f'delegate_env: refused: this review run could not post its own review; {refusal}', file=sys.stderr)
        return REFUSED
    except RouteRefused:
        print('delegate_env: refused: use an open dispatch id and its routed agent, install and model', file=sys.stderr)
        return REFUSED
    except sandbox_policy.Unavailable as error:
        refused(error)
        print(sandbox_policy.refusal(error.cause), file=sys.stderr)
        return REFUSED
    except (Refused, ProgramRefused, FolderRefused) as refusal:
        refused(refusal)
        print(f'delegate_env: refused: {refusal}', file=sys.stderr)
        return REFUSED
    except (OSError, ValueError, UnicodeError) as error:
        refused(error)
        print('delegate_env: refused', file=sys.stderr)
        return REFUSED
    finally:
        try:
            sandbox_policy.unpin(copies)
            remove_staged_drain(drain)
            if sandbox is not None:
                sandbox.close()
        finally:
            with suppress(OSError):  # a failed release keeps the id unavailable and preserves the child status
                launch.close()


if __name__ == '__main__':
    raise SystemExit(main())
