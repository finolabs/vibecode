# Frozen reader functions from skills/delegate/scripts/afk.py at e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
# Test fixture for settings parity; not imported by product code.
import hashlib
import json
import re
import data_root as dr
from types import SimpleNamespace
from baseline_project_progress import host_section
slots = SimpleNamespace(HOST_LIMIT=262144, host_section=host_section)


DEFAULTS = {'Hosts': 'Claude Code', 'Lease hours': 8, 'Quota floor percent': 15}


CONSENT = 'Excerpts leave the machine'


THIRD_PARTY = 'Third-party instructions'


DEFAULT_BRANCH = 'Default branch'


CHOICES = {THIRD_PARTY: ('guard', 'open'), DEFAULT_BRANCH: ('guard', 'open')}


AFK_HOSTS = {'Claude Code', 'Codex', 'Antigravity'}


MODE = 'Mode'


LIMITS = ('Max runs', 'Max runtime minutes', 'Max actions per hour')


RETIRED = {MODE, *LIMITS, 'Task choice', 'Push and pull requests', 'Merge', 'Trusted authors', 'Production',
           'Real users and customer data', 'Unrecoverable deletion', 'Messages outside the repository',
           'Tags and releases', 'Publishing', 'Shared settings', 'Recoverable deletion', 'Repository comments',
           'Non-production targets', 'Production targets', 'Test commands', 'Top-level files', 'Release targets'}


STRICT_REMOVED = ('afk: `strict` was removed in 0.3.3; the Mode line is no longer read and this lease runs the one afk '
                  'mode. Write a host deny rule for anything that must stay forbidden while you are away.')


LIMITS_REMOVED = ('afk: Max runs, Max runtime minutes and Max actions per hour were removed in 0.3.3 and are no longer '
                  'read; Lease hours still ends the lease.')


NUMBERS = {'Lease hours': (1, 24), 'Quota floor percent': (0, 100)}


def read_settings():
    """(settings, notices) of the `## afk` section: the values `check` reads and the fixed lines `start` prints for
    retired lines it found."""
    text = dr.read_data('host.md', slots.HOST_LIMIT).decode('utf-8')
    start, body, end = slots.host_section(text, 'afk')
    if start == body == end:
        raise ValueError('afk setup is missing')
    result, seen, notices = {**DEFAULTS, THIRD_PARTY: 'guard', DEFAULT_BRANCH: 'guard', CONSENT: 'no'}, set(), []
    for line in text[body:end].splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r'- ([A-Za-z -]+): (.+)', line)
        if not match or match[1] not in {*DEFAULTS, *CHOICES, CONSENT, *RETIRED} or match[1] in seen:
            raise ValueError('afk setup is invalid')
        key, value = match.groups()
        seen.add(key)
        if key in RETIRED:
            # Not read (decisions 3 and 4 of docs/specs/afk-one-mode.md); only these two get a line at start.
            if key == MODE and value == 'strict' and STRICT_REMOVED not in notices:
                notices.append(STRICT_REMOVED)
            elif key in LIMITS and LIMITS_REMOVED not in notices:
                notices.append(LIMITS_REMOVED)
            continue
        if key in CHOICES:
            if value not in CHOICES[key]:
                raise ValueError('afk setup has an invalid choice')
        elif key == CONSENT:
            value = 'yes' if value == 'yes' else 'no'
        elif key in NUMBERS:
            lower, upper = NUMBERS[key]
            if not re.fullmatch(r'[0-9]{1,5}', value) or not lower <= int(value) <= upper:
                raise ValueError('afk setup has an invalid limit')
            value = int(value)
        elif key == 'Hosts':
            hosts = value.split(', ')
            if len(hosts) != len(set(hosts)) or not set(hosts) <= AFK_HOSTS:
                raise ValueError('afk setup has invalid hosts')
        result[key] = value
    return result, notices


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
