#!/usr/bin/env python3
"""Construct child environments from named allowlists; never diagnose their values."""
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

# USER and LOGNAME hold the account name, not a secret; Claude Code on macOS finds its Keychain login by USER.
ACCOUNT_NAMES = ('USER', 'LOGNAME')
BASE_NAMES = ('PATH', 'HOME', 'LANG', 'TMPDIR', *ACCOUNT_NAMES, 'FNL_DISPATCH_ID', 'FNL_RUN_ROLE')
RESERVED_DELEGATE_NAMES = (set(BASE_NAMES) - set(ACCOUNT_NAMES)) | {'CLAUDE_CONFIG_DIR', 'CODEX_HOME'}
# The ids `ledger.py start` writes; with FNL_RUN_ROLE=worker they mark a run `delegate_env.py` launched (worker mode).
DISPATCH_ID = re.compile(r'd[0-9]{8}-[0-9]{6}-[0-9a-f]{4}')
# Plugin hooks a caller may switch off in a child; the only explicit value they take is `off`.
HOOK_SWITCHES = ('FNL_AFK_STOP', 'FNL_AFK_PERMIT', 'FNL_PROOF_NUDGE')
NAME = re.compile(r'^[A-Z][A-Z0-9_]{0,63}$')
SENSITIVE = re.compile(r'KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|SESSIONID|SESSID|(?:^|_)(?:PASS|PASSWD|PASSPHRASE|AUTH|COOKIE|COOKIES|SESSION|PRIVATE)(?:_|$)')
DENIED = re.compile(r'^(?:LD_|DYLD_|PYTHON|PERL5|RUBY|GIT_)|^(?:BASH_ENV|ENV|NODE_OPTIONS|NODE_EXTRA_CA_CERTS|REQUESTS_CA_BUNDLE|CURL_CA_BUNDLE|NODE_TLS_REJECT_UNAUTHORIZED|NODE_PATH|PERLLIB|SHELLOPTS|PS4|PROMPT_COMMAND|JAVA_TOOL_OPTIONS)$|_PROXY$|^SSL_CERT_')


def worker_mode(source=None):
    """True only when FNL_RUN_ROLE is `worker` and FNL_DISPATCH_ID is a valid dispatch id (docs/specs/worker-mode.md)."""
    source = os.environ if source is None else source
    ident = source.get('FNL_DISPATCH_ID')
    return (source.get('FNL_RUN_ROLE') == 'worker' and isinstance(ident, str)
            and DISPATCH_ID.fullmatch(ident) is not None)


REFUSAL = 'coordinator-only; report to the coordinator'
WORKER_REFUSED = 125


def refuse_in_worker_mode(source=None):
    """Exit 125 with REFUSAL on stderr in worker mode; call only at a command-line entry (docs/specs/worker-mode.md B1)."""
    if worker_mode(source):
        print(REFUSAL, file=sys.stderr)
        raise SystemExit(WORKER_REFUSED)


def validate_name(name):
    # FNL_STATE_DIR is never forwarded: a child gets FNL_METRICS=off instead (see environment).
    if not isinstance(name, str) or not NAME.fullmatch(name) or DENIED.search(name) or name == 'FNL_STATE_DIR':
        raise ValueError('refused environment name')
    return name


def _metrics_off(source):
    """fnl_metrics.command_writes_off for this folder: FNL_METRICS off in any case, or FNL_STATE_DIR present at all."""
    return source.get('FNL_METRICS', '').lower() == 'off' or 'FNL_STATE_DIR' in source


def checked_config_dir(value):
    """No-follow folder walk, matching the quota probe's directory boundary."""
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('refused config directory')
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in (*path.parts[1:], None):
            info = os.fstat(fd)
            last = part is None
            if (info.st_uid not in ({os.getuid()} if last else {0, os.getuid()})
                    or info.st_mode & 0o022 or not stat.S_ISDIR(info.st_mode)):
                raise ValueError('refused config directory')
            try:
                os.stat('.git', dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise ValueError('refused config directory')
            if not last:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
    finally:
        os.close(fd)


def environment(source=None, names=(), explicit=None):
    """Read only selected keys. Callers supply synthetic mappings in tests."""
    source = os.environ if source is None else source
    names = tuple(names)
    if len(set(names)) != len(names):
        raise ValueError('duplicate environment name')
    for name in names:
        validate_name(name)
    # Older allowlists can still name account variables already supplied by BASE_NAMES.
    additions = (name for name in names if name not in ACCOUNT_NAMES)
    # FNL_METRICS is reserved for the derived literal `off` below; a named copy never carries the raw value.
    result = {name: source[name] for name in (*BASE_NAMES, *additions) if name in source and name != 'FNL_METRICS'}
    if _metrics_off(source):
        result['FNL_METRICS'] = 'off'  # the caller's metrics off switch reaches the child; the override path never does
    for name, value in (explicit or {}).items():
        if name in HOOK_SWITCHES and value == 'off':
            result[name] = 'off'  # A switch may only turn a plugin hook off in the child, never on.
            continue
        # Only the Claude and Codex command forms select a login directory explicitly.
        if name not in ('CLAUDE_CONFIG_DIR', 'CODEX_HOME'):
            raise ValueError('refused explicit environment setting')
        checked_config_dir(value)
        result[name] = str(value)
    return result


def main():
    argv = sys.argv[1:]
    if argv[:1] == ['--']:
        argv = argv[1:]
    if not argv:
        print('run_env: refused', file=sys.stderr)
        return 2
    try:
        return subprocess.call(argv, env=environment())
    except (OSError, ValueError):
        print('run_env: refused', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
