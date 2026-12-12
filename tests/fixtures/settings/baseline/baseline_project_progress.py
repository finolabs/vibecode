# Frozen copy of the reader functions of scripts/project_progress.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
# Test fixture for tests/test_settings_parity.py (docs/specs/settings-file.md part 8.3); not imported by product code.
import datetime
import math
import os
import re
import shlex
import stat
import sys
from pathlib import Path

import data_root
import data_root as dr


def host_section(text, title="Project progress"):
    """Return authoritative section bounds, ignoring fenced examples; ambiguity fails closed."""
    headings, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None and re.match(r'^#{1,2} ', line):
            headings.append((offset, offset + len(line), line.strip()))
        offset += len(line)
    indexes = [i for i, (_, _, heading) in enumerate(headings) if heading == '## ' + title]
    if fence is not None or len(indexes) > 1:
        raise ValueError('ambiguous host')
    if not indexes:
        return len(text), len(text), len(text)
    index = indexes[0]
    start, body, _ = headings[index]
    end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
    return start, body, end


def config():
    if os.environ.get('FNL_PROGRESS', '').lower() == 'off':
        return None
    try:
        text = dr.read_data('host.md', 262144).decode('utf-8')
        _, body, end = host_section(text)
        values = {}
        for line in text[body:end].splitlines():
            if not line.strip():
                continue
            match = re.fullmatch(r'(?:- )?(Project progress|Task file|Ledger project): (.+)', line)
            if not match or match[1] in values:
                return None
            values[match[1]] = match[2]
        if values.get('Project progress', 'on') != 'on':
            return None
        # Global Task file / Ledger project lines left from before 0.2.5 keep the section valid but are never read.
        return {key: value for key, value in values.items() if key == 'Project progress'}
    except (OSError, ValueError, UnicodeError):
        return None


AWAY_USER = {'Third-party instructions': ('guard', 'open'), 'Default branch': ('guard', 'open')}
AWAY_DEFAULTS = {'Third-party instructions': 'guard', 'Default branch': 'guard'}


def user_away():
    """The user-scope values of the away keys in host.md `## afk`, for the setup preview only.

    A missing section, an unreadable host file or an unknown value reads as not set; `afk.py` stays the reader
    that enforces them.
    """
    try:
        text = dr.read_data('host.md', 262144).decode('utf-8')
        start, body, end = host_section(text, 'afk')
    except (OSError, ValueError, UnicodeError):
        return {}
    if start == body == end:
        return {}
    found = dict(AWAY_DEFAULTS)
    for line in text[body:end].splitlines():
        match = re.fullmatch(r'- ([A-Za-z -]+): (.+)', line)
        if match and match[1] in AWAY_USER:
            found[match[1]] = match[2] if match[2] in AWAY_USER[match[1]] else 'not set'
    return found
