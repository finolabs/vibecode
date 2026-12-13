"""Read and render the private record of a repository's development build."""
import json
import os
import re
import stat

import data_root as dr
from project_store import CODE, git_query as git, repository_code

STATE = 'state/dev-build'
BRANCH = re.compile(r'dev/v[0-9]+\.[0-9]+\.[0-9]+')
COMMIT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
TIME = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+00:00')
OUTCOMES = ('confirmed', 'unconfirmed', 'failed', 'returned')
FIELDS = {'commit', 'branch', 'time', 'outcome', 'previous_good_commit'}


def filename(code):
    if not CODE.fullmatch(code):
        raise ValueError('invalid repository code')
    return code + '.json'


def read_record(folder, code):
    """Return a validated record. Invalid bytes cannot reach Git arguments or user output."""
    try:
        raw, info = dr.read_file_stat(folder, filename(code), 4096)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or len(raw) > 4096):
            return {}
        record = json.loads(raw)
        if not isinstance(record, dict) or record.keys() != FIELDS or record['outcome'] not in OUTCOMES:
            return {}
        if any(value is not None and (not isinstance(value, str) or not COMMIT.fullmatch(value))
               for value in (record['commit'], record['previous_good_commit'])):
            return {}
        branch, timestamp = record['branch'], record['time']
        if not isinstance(timestamp, str) or not TIME.fullmatch(timestamp):
            return {}
        if record['commit'] is None:
            return record if branch is None else {}
        return record if isinstance(branch, str) and BRANCH.fullmatch(branch) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def write_record(folder, code, record):
    dr.atomic_write(folder, filename(code), json.dumps(record, separators=(',', ':')).encode() + b'\n')


def status(root):
    """Describe the active commit using its recorded branch's current local tip, or return 'none'."""
    if root is None:
        return 'none'
    try:
        code = repository_code(root)
        with dr.data_folder(STATE, private=True) as folder:
            record = read_record(folder, code)
    except (OSError, ValueError):
        return 'none'
    commit = record.get('commit')
    if not commit:
        return 'none'
    branch = record['branch']
    rc, count = git(root, 'rev-list', '--count', f'{commit}..refs/heads/{branch}')
    count = count.strip()
    behind = count if rc == 0 and re.fullmatch(r'[0-9]+', count) else 'unknown'
    return f'{commit} on {branch} at {record["time"]}, {behind} behind'
