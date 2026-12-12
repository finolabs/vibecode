"""The local shared repository registry. It offers repositories at start, with no lease authority."""
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

import away_lease
import data_root as dr
import project_store as store

NAME = 'repositories.json'
CAP = 64 * 1024
UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
SESSION_IDS = {host: re.compile(pattern) for host, pattern in {
    'claude-code': rf'(?:{UUID}|local_(?:[A-Za-z0-9]{{16,64}}|{UUID}))',
    'codex': UUID,
    'antigravity': UUID,
}.items()}


def session_valid(host, session):
    return (isinstance(host, str) and host in SESSION_IDS and isinstance(session, str)
            and SESSION_IDS[host].fullmatch(session) is not None)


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
        isinstance(coordinator, dict) and set(coordinator) == {'host', 'session', 'updated'}
        and session_valid(coordinator['host'], coordinator['session']) and away_lease.finite(coordinator['updated']))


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
    """Publish a registry while afk holds the lease state lock for the entire edit."""
    raw = json.dumps({'version': 1, 'repositories': entries}, ensure_ascii=False, separators=(',', ':')).encode()
    if len(raw) > CAP:
        raise ValueError('registry exceeds 64 KiB')
    dr.atomic_write(folder, NAME, raw)
