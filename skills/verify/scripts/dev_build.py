#!/usr/bin/env python3
"""Apply or return from the repository's approved development build on this machine."""
import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import checks
import data_root as dr
import dev_build_config as config
import dev_build_state as state
import project_progress as pp
import run_env


def run_command(name, argv, root):
    """Run a previously approved array. Only `current` needs its stdout in memory."""
    try:
        done = subprocess.run(checks.launch_argv('dev build ' + name, argv, max_minutes=15 if name == 'current' else 30), cwd=root,
                              env=run_env.environment(), stdout=subprocess.PIPE if name == 'current' else None,
                              stdin=subprocess.DEVNULL, check=False)
        return done.returncode, done.stdout or b''
    except (OSError, subprocess.SubprocessError):
        return 1, b''


def apply(root, commands, folder, code, previous):
    if pp.release_flow(root)['dev-build'][0] != 'on':
        raise checks.Refused('dev-build is off')
    rc, ref = checks.git(root, 'symbolic-ref', '--quiet', 'HEAD')
    branch = ref.strip().removeprefix('refs/heads/')
    if rc or not ref.startswith('refs/heads/') or not state.BRANCH.fullmatch(branch):
        raise checks.Refused('the checkout must be on dev/vX.Y.Z')
    commit = checks.head(root)
    if not commit or not checks.clean(root):
        raise checks.Refused('the checkout must have a clean tree at a commit')
    if 'backup' in commands and run_command('backup', commands['backup'], root)[0]:
        raise checks.Refused('backup failed; no development build was applied')
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    prior = previous.get('commit')
    if run_command('apply', commands['apply'], root)[0]:
        try:
            state.write_record(folder, code, dict(commit=prior, branch=previous.get('branch'),
                                                  time=previous.get('time', now), outcome='failed',
                                                  previous_good_commit=prior))
        except OSError:
            raise checks.Refused('apply failed and the record could not be saved; '
                                 'run dev_build.py return to restore the stable build') from None
        raise checks.Refused('apply failed; run dev_build.py return to restore the stable build')
    outcome = 'unconfirmed'
    if 'current' in commands:
        _, output = run_command('current', commands['current'], root)
        if commit[:7].encode() in output:
            outcome = 'confirmed'
    state.write_record(folder, code, dict(commit=commit, branch=branch, time=now, outcome=outcome,
                                          previous_good_commit=prior))
    print(f'Development build {commit}: {outcome}.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('show', 'apply', 'return', 'status'))
    action = parser.parse_args(argv).action
    if action in ('apply', 'return'):
        if run_env.worker_mode():
            print(run_env.REFUSAL, file=sys.stderr)
            return run_env.WORKER_REFUSED
    try:
        if action == 'status':
            print(state.status(pp.find_root(os.getcwd())))
            return 0
        root, code = checks.repository()
        if action == 'show':
            for key, (value, source) in pp.release_flow(root).items():
                print(f'{key}: {value} ({source})')
            return config.show(code, root)
        commands, reason = config.approved(code, root)
        if reason:
            raise checks.Refused(f'{config.FILE} is unset ({reason}); approve it through setup')
        with dr.data_folder(state.STATE, create=True, private=True) as folder:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous = state.read_record(folder, code)
            if action == 'apply':
                apply(root, commands, folder, code, previous)
            else:
                if run_command('return', commands['return'], root)[0]:
                    raise checks.Refused('return failed')
                state.write_record(folder, code, dict(commit=None, branch=None,
                                                      time=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                                                      outcome='returned', previous_good_commit=previous.get('commit')))
                print('Return command succeeded. Stable version unverified.')
        return 0
    except checks.Refused as error:
        print(f'Development build: {error}.', file=sys.stderr)
    except (OSError, ValueError, RecursionError):
        print('Development build: unsafe repository or unavailable private state.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
