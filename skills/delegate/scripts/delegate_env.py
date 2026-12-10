#!/usr/bin/env python3
"""Rule 2 dispatch wrapper. Canonical host config stores names and consent only.

The child's stdin is closed (`/dev/null`): briefs travel in argv. Only an Antigravity child gets the caller's stdin, and
only when it is a regular file, because the `agybird` runner reads its brief there.

The dispatch id (argument or inherited FNL_DISPATCH_ID) must name an unused start for the launched agent, install and applicable model.
Every child gets that id in FNL_DISPATCH_ID and FNL_RUN_ROLE=worker, the worker-mode signal (docs/specs/worker-mode.md).
After the child exits, when FNL_DISPATCH_ID holds a valid dispatch id, it appends one `ended` line (id, time, exit
code, `hard_cap` or `load_guard`) to the dispatch ledger, then starts the detached shadow drain from a private copy
of its worker taken before the child started. Failures are silent.

With the opt-in shared sandbox on (`sandbox_policy.py`), a covered child runs inside `srt` or is refused. An
argument that turns a host's own sandbox off is refused for every run outside it.
"""
import argparse
from contextlib import ExitStack, suppress
import hashlib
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
import run_env
import sandbox_policy

REFUSED = 125

FAMILIES = ('claude', 'codex', 'antigravity', 'zcode')
DISPATCH_ID = re.compile(r'd[0-9]{8}-[0-9]{6}-[0-9a-f]{4}')  # the ids `ledger.py start` writes


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print('delegate_env: refused', file=sys.stderr)
        raise SystemExit(REFUSED)


def names_from_host(text, family):
    return parse_section(text, family)[0]


def parse_section(text, family):
    """(approved names for `family`, whether the active section holds the legacy `- codex: CODEX_HOME` row)."""
    if family not in FAMILIES:
        raise ValueError('refused family')
    # Documentation is never an opt-in; unterminated comments fail closed.
    parts, position = [], 0
    while True:
        start = text.find('<!--', position)
        if start < 0:
            parts.append(text[position:])
            break
        parts.append(text[position:start])
        end = text.find('-->', start + 4)
        if end < 0:
            raise ValueError('invalid environment section')
        position = end + 3
    text = ''.join(parts)
    if '-->' in text:
        raise ValueError('invalid environment section')
    # A fenced example is documentation too: its lines are neither headings nor rows (an unclosed fence runs to the
    # end, so nothing after it is read as a setting).
    lines, fence = [], None
    for line in text.splitlines():
        marker = re.match(r' {0,3}(`{3,}|~{3,})', line)
        if fence is None and marker:
            fence = marker[1]
        elif fence is not None and marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) \
                and not line.strip()[len(marker[1]):].strip():
            fence = None
        elif fence is None:
            lines.append(line)
            continue
        lines.append('')
    headings = [i for i, line in enumerate(lines) if line.rstrip() == '## Delegate environment']
    if not headings:
        return [], False
    if len(headings) != 1:
        raise ValueError('duplicate section')
    begin = headings[0] + 1
    end = next((i for i in range(begin, len(lines)) if lines[i].startswith('## ')), len(lines))
    names = {f: [] for f in FAMILIES}
    empty, legacy = set(), False
    for line in lines[begin:end]:
        if not line.strip():
            continue
        match = re.fullmatch(r'- (claude|codex|antigravity|zcode): ([A-Z][A-Z0-9_]{0,63}|none)(; approved: yes)?', line)
        if not match:
            raise ValueError('invalid environment section')
        agent, name, approval = match.groups()
        if agent == 'codex' and name == 'CODEX_HOME':
            if legacy or 'codex' in empty:
                raise ValueError('duplicate environment name')
            legacy = True  # legacy pass-through row: `environment` migrates it to the checked folder form
            continue
        if name == 'none':
            if agent in empty or names[agent] or approval:
                raise ValueError('duplicate environment name')
            empty.add(agent)
            continue
        if name == 'FNL_STATE_DIR':
            continue  # legacy row saved before 0.3.5: never forwarded (the child gets FNL_METRICS=off), others still apply
        run_env.validate_name(name)
        if agent in empty or name in names[agent] or name in (*run_env.BASE_NAMES, 'CLAUDE_CONFIG_DIR', 'CODEX_HOME'):
            raise ValueError('duplicate environment name')
        if run_env.SENSITIVE.search(name) and not approval:
            raise ValueError('missing individual approval')
        names[agent].append(name)
    if legacy and 'codex' in empty:
        raise ValueError('duplicate environment name')
    return names[family], legacy


def environment_options(family, source=None, host_text=None, config_dir=None, codex_home=None):
    if host_text is None:
        try:
            host_text = dr.read_data('host.md').decode('utf-8')
        except FileNotFoundError:
            host_text = ''
    names, legacy = parse_section(host_text, family)
    if family == 'codex' and codex_home is None and legacy:
        # Migration (review of PR 420): a `- codex: CODEX_HOME` row once passed the variable through unchecked. It now
        # selects the inherited folder through the checked folder form, as `--codex-home` does; other families ignore it.
        inherited = (os.environ if source is None else source).get('CODEX_HOME')
        if inherited:
            codex_home = inherited
    if config_dir is not None and family != 'claude':
        raise ValueError('refused config directory')
    if codex_home is not None and family != 'codex':
        raise ValueError('refused config directory')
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


def prepare_logs():
    import log_scan
    with log_scan.folder_descriptor():
        pass


def stop_group(child, *, hard_cap):
    """Keep the leader unreaped throughout the grace period so its group id cannot be reused."""
    try:
        if child.poll() is not None or os.getpgid(child.pid) != child.pid:
            return False
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    time.sleep(10)
    if hard_cap:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
    else:
        with suppress(Exception):  # A failed load sample never authorizes escalation.
            from agent_processes import group_load
            if group_load(child.pid)[0] is not None:
                os.killpg(child.pid, signal.SIGKILL)
    return True


def watch_load(child, guard, deadline):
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
    while child.poll() is None:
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
        try:
            child.wait(timeout=max(0, wake - time.monotonic()))
            break
        except subprocess.TimeoutExpired:
            continue
    return None


def check_dispatch_program(family, argv):
    """Check the actual launch word, never a program nested in another launcher's arguments."""
    program = Path(argv[0])
    if not program.is_absolute() or not program.is_file() or not os.access(program, os.X_OK):
        raise ValueError('unrecorded program')
    if family == 'zcode':
        text = dr.read_data('host.md').decode()
        _, rows = load_guard_config.heavy_jobs(text, '## ZCode')
        paths = [row[len('- Executable: '):] for row in rows.values() if row.startswith('- Executable: ')]
        if len(paths) != 1 or not Path(paths[0]).is_absolute():
            raise ValueError('unrecorded program')
        if argv[0] != paths[0]:
            raise ValueError('unrecorded program')
        return
    from quota_probe import canonical_config
    entry = canonical_config(strict=True).get('agy' if family == 'antigravity' else family, {})
    recorded = entry.get('executable')
    if argv[0] != recorded or str(program.resolve(strict=True)) != entry.get('resolved'):
        raise ValueError('unrecorded program')


class RouteRefused(ValueError):
    """The command does not match an open routed dispatch."""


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


def validate_dispatch(family, argv, folder, launch, ident):
    """Claim the dispatch and match the agent, install and applicable model before spawning."""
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

    if family == 'zcode':
        return release  # Its install selects the model.
    model = starts[0].get('model')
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
    return release


def record_ended(code, ident):
    """Append `{"event": "ended", "id", "ts", "exit"}` for the validated dispatch; silent on any failure.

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
                                  'ts': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'exit': code})
        return True
    except Exception:
        return False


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


def main():
    from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
    refuse_in_worker_mode()
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--dispatch-id')
    parser.add_argument('--hard-cap-minutes')
    parser.add_argument('--family', required=True, choices=FAMILIES)
    parser.add_argument('--claude-config-dir')
    parser.add_argument('--codex-home')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    argv = args.command[1:] if args.command[:1] == ['--'] else args.command
    sandbox, copies, drain = None, [], None
    launch = ExitStack()
    try:
        if not argv:
            raise ValueError('missing command')
        if args.dispatch_id is not None or args.hard_cap_minutes is not None:
            family = ('--family', args.family)
            cap = ('--hard-cap-minutes', args.hard_cap_minutes)
            options = [family, ('--dispatch-id', args.dispatch_id), cap,
                       ('--claude-config-dir', args.claude_config_dir), ('--codex-home', args.codex_home)]
            if args.dispatch_id is None and sys.argv[1:2] == ['--hard-cap-minutes']:
                # Older capped launches carry the id in the environment and put the cap first.
                options[:3] = [cap, family]
            expected = [word for option, value in options if value is not None for word in (option, value)]
            if sys.argv[1:] != [*expected, '--', *argv]:
                raise ValueError('invalid wrapper arguments')
            if args.dispatch_id is not None:
                reserved = {option for option, _ in options}
                if '--' in argv or any(word.partition('=')[0] in reserved for word in argv):
                    raise ValueError('repeated wrapper argument')
        ident = os.environ.get('FNL_DISPATCH_ID')
        if args.dispatch_id is not None:
            if not DISPATCH_ID.fullmatch(args.dispatch_id) or (ident is not None and ident != args.dispatch_id):
                raise ValueError('invalid dispatch id')
            ident = args.dispatch_id
            check_dispatch_program(args.family, argv)
        cap = None
        if args.hard_cap_minutes is not None:
            if not re.fullmatch(r'[0-9]+', args.hard_cap_minutes):
                raise ValueError('invalid cap')
            cap = int(args.hard_cap_minutes)
            if not 1 <= cap <= 1440 or signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
                raise ValueError('cannot supervise capped group')
        names, explicit = environment_options(args.family, config_dir=args.claude_config_dir, codex_home=args.codex_home)
        folder = explicit.get('CODEX_HOME', explicit.get('CLAUDE_CONFIG_DIR'))
        release = validate_dispatch(args.family, argv, folder, launch, ident or '')
        env = run_env.environment(names=names, explicit=explicit)
        # Worker mode (docs/specs/worker-mode.md): every child carries its validated id and the fixed role marker.
        env['FNL_DISPATCH_ID'] = ident
        env['FNL_RUN_ROLE'] = 'worker'
        prepare_logs()
        sandbox = sandbox_policy.prepare(args.family, argv, env)
        if sandbox is not None:
            argv = [*sandbox.prefix, *argv]
            env.update(sandbox.env)
        else:
            argv, copies = sandbox_policy.pin_settings(args.family, argv)
            if sandbox_policy.bypasses(args.family, argv):
                raise ValueError('bypass outside the shared sandbox')
        # A piped stdin that never closes makes `codex exec` wait for EOF forever; a file always ends.
        stdin = None if args.family == 'antigravity' and stdin_is_file() else subprocess.DEVNULL
        if ident:
            drain = stage_event_drain(sandbox)  # before the child starts, so it holds nothing the child wrote
        guard = load_guard_config.configuration()
        stopped = None
        if guard is None and cap is None:
            code = subprocess.call(argv, env=env, stdin=stdin)
        else:
            child = subprocess.Popen(argv, env=env, stdin=stdin, start_new_session=True)
            deadline = time.monotonic() + cap * 60 if cap is not None else None
            awake = None
            if cap is not None and sys.platform == 'darwin':
                with suppress(Exception):  # Sleep prevention is optional.
                    awake = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(child.pid)],
                                             env=run_env.environment(source={}), stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                stopped = watch_load(child, guard, deadline)
                code = child.wait()
            finally:
                if awake is not None:
                    with suppress(OSError, subprocess.SubprocessError):
                        awake.kill()
                        awake.wait()
        if sandbox is not None and code < 0:
            code = 128 - code  # a signal that ended `srt` itself reads like one that ended the agent
        if ident and record_ended(stopped or code, ident):
            if start_event_drain(ident, drain) is True:
                drain = None  # the worker removes its own copy when it ends
        else:
            release.pop_all()  # keep the reservation when the ledger cannot record the exit
        if stopped:
            return 124 if stopped == 'hard_cap' else 1
        return code if 0 <= code <= 255 and code != REFUSED else 1
    except RouteRefused:
        print('delegate_env: refused: use an open dispatch id and its routed agent, install and model', file=sys.stderr)
        return REFUSED
    except sandbox_policy.Unavailable as error:
        print(sandbox_policy.refusal(error.cause), file=sys.stderr)
        return REFUSED
    except (OSError, ValueError, UnicodeError):
        print('delegate_env: refused', file=sys.stderr)
        return REFUSED
    finally:
        with suppress(OSError):  # a failed release keeps the id unavailable and preserves the child status
            launch.close()
        sandbox_policy.unpin(copies)
        remove_staged_drain(drain)
        if sandbox is not None:
            sandbox.close()


if __name__ == '__main__':
    raise SystemExit(main())
