"""The shared local repository registry for afk and handoff. It grants no lease authority."""
from contextlib import contextmanager
import hashlib
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

from assignments import NAME as INSTALL_NAME
import away_lease
import data_root as dr
import project_store as store

NAME = 'repositories.json'
CAP = 64 * 1024
UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
CLI_ID = re.compile(UUID)
DESKTOP_ID = re.compile(rf'local_{UUID}')
HOST_FAMILY = {'claude-code': 'claude', 'codex': 'codex', 'antigravity': 'antigravity'}
SESSION_IDS = {host: re.compile(pattern) for host, pattern in {
    'claude-code': rf'(?:{UUID}|local_(?:[A-Za-z0-9]{{16,64}}|{UUID}))',
    'codex': UUID,
    'antigravity': UUID,
}.items()}


def session_valid(host, session):
    return (isinstance(host, str) and host in SESSION_IDS and isinstance(session, str)
            and SESSION_IDS[host].fullmatch(session) is not None)


def install_valid(host, install):
    return install is None or (isinstance(install, str) and INSTALL_NAME.fullmatch(install) is not None
                               and install.startswith(HOST_FAMILY[host]))


def resolved_install(host):
    from delegate_env import launch_install

    family = HOST_FAMILY[host]
    variable = {'claude': 'CLAUDE_CONFIG_DIR', 'codex': 'CODEX_HOME'}.get(family)
    folder = (os.environ.get(variable) or None) if variable else None
    try:
        install = launch_install(family, family, folder)
    except (OSError, ValueError):
        return None
    return install if install_valid(host, install) else None


def coordinator_record(host, session, current, previous, *, install=None, previous_holder=None):
    if install is None:
        install = resolved_install(host)
    if host == 'claude-code' and CLI_ID.fullmatch(session):
        desktop = os.environ.get('CLAUDE_CODE_HOST_SESSION_ID', '')
        if session == os.environ.get('CLAUDE_CODE_SESSION_ID') and DESKTOP_ID.fullmatch(desktop):
            session = desktop
        elif previous and previous['host'] == host and previous['session'].startswith('local_'):
            other_install = install is not None and previous['install'] not in (None, install)
            # A holder recorded with the desktop ID could be this CLI session's other ID.
            other_holder = previous_holder is not None and previous_holder not in {
                hashlib.sha256(value.encode()).hexdigest() for value in (session, previous['session'])
            }
            if not (other_install or other_holder):
                return previous
    return dict(host=host, install=install, session=session, updated=current)


def display_text(value):
    return isinstance(value, str) and value and all(
        unicodedata.category(ch)[0] != 'C' and unicodedata.category(ch) not in {'Zl', 'Zp'} for ch in value)


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate JSON key')
    return result


def valid_entry(entry):
    if (not isinstance(entry, dict) or set(entry) != {'name', 'checkout', 'coordinator'}
            or not display_text(entry['name']) or not display_text(entry['checkout'])):
        return False
    checkout = Path(entry['checkout'])
    if (not checkout.is_absolute() or os.path.normpath(entry['checkout']) != entry['checkout']
            or not checkout.name or checkout.name != entry['name']):
        return False
    coordinator = entry['coordinator']
    return coordinator is None or (
        isinstance(coordinator, dict) and set(coordinator) == {'host', 'install', 'session', 'updated'}
        and session_valid(coordinator['host'], coordinator['session'])
        and install_valid(coordinator['host'], coordinator['install']) and away_lease.finite(coordinator['updated']))


def read(folder):
    """Read one strict registry from a safe descriptor. Unsafe or invalid state raises."""
    try:
        raw, info = dr.read_file_stat(folder, NAME, CAP)
    except FileNotFoundError:
        return {}
    if (len(raw) > CAP or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError('unsafe registry')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    except RecursionError:
        raise ValueError('invalid registry') from None
    if (not isinstance(value, dict) or set(value) != {'version', 'repositories'}
            or type(value['version']) is not int or value['version'] != 1
            or not isinstance(value['repositories'], dict) or len(value['repositories']) > away_lease.MAX_REPOSITORIES
            or not all(away_lease.DIGEST.fullmatch(key) and valid_entry(entry)
                       for key, entry in value['repositories'].items())):
        raise ValueError('invalid registry')
    return value['repositories']


def snapshot():
    try:
        with dr.data_folder() as folder:
            return read(folder)
    except FileNotFoundError:
        return {}


@contextmanager
def locked_state():
    """The private lease state and its nonblocking lock, shared by registry and lease writers."""
    root = dr.consent_root()
    if root is None:
        raise ValueError('afk data root is invalid')
    # The default anchor also must not be inside a repository.
    with dr.root_folder(create=True):
        pass
    with dr.relocated_folder(root):
        pass
    with dr.data_folder('state', create=True, private=True) as state:
        with dr.descend(state, 'autopilot', create=True, private=True) as folder:
            away_lease.private_info(folder, 'lock')
            fd = os.open('lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)
            try:
                away_lease.private_info(folder, 'lock')
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                yield folder
            finally:
                os.close(fd)


def checkout_state(key, checkout):
    if store.identity_digest(checkout) != key:
        return 'identity mismatch'
    try:
        os.lstat(checkout)
    except FileNotFoundError:
        return 'missing checkout'
    except OSError:
        return 'identity mismatch'
    ident, current_key = away_lease.repository_identity(checkout)
    return 'ready' if current_key == key and str(ident.main) == checkout else 'identity mismatch'


def rows(entries, current):
    result = []
    for key, entry in sorted(entries.items(), key=lambda item: (item[1]['name'].casefold(), item[1]['checkout'])):
        coordinator = entry['coordinator']
        if coordinator is not None:
            coordinator = dict(coordinator, age_seconds=max(0, int(current - coordinator['updated'])))
        result.append(dict(entry, identity=key, state=checkout_state(key, entry['checkout']), coordinator=coordinator))
    return result


def write(folder, entries):
    """Publish a registry while the writer holds the lease state lock for the entire edit."""
    raw = json.dumps({'version': 1, 'repositories': entries}, ensure_ascii=False, separators=(',', ':')).encode()
    if len(raw) > CAP:
        raise ValueError('registry exceeds 64 KiB')
    dr.atomic_write(folder, NAME, raw)


def record_coordinator(main, key, host, session, current, *, previous_holder=None):
    """Record a repository save or takeover without consulting or modifying lease coverage."""
    checkout = str(main)
    with locked_state(), dr.data_folder() as root:
        entries = read(root)
        if checkout_state(key, checkout) != 'ready' or any(
                entry['checkout'] == checkout and key != other for other, entry in entries.items()):
            raise ValueError('registered checkout identity mismatch')
        if key not in entries and len(entries) >= away_lease.MAX_REPOSITORIES:
            raise ValueError('registry is full')
        entry = dict(name=main.name, checkout=checkout, coordinator=None)
        if session_valid(host, session):
            previous = entries[key]['coordinator'] if key in entries else None
            entry['coordinator'] = coordinator_record(host, session, current, previous, previous_holder=previous_holder)
            if entry['coordinator'] is previous:
                return
        elif key in entries:
            return  # a session-only identifier cannot replace an observed coordinator
        if not valid_entry(entry):
            raise ValueError('invalid registry entry')
        entries[key] = entry
        write(root, entries)
