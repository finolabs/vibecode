# Frozen copy of the reader functions of scripts/load_guard_config.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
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


SECTION = '## Heavy jobs'


ON = '- Load guard: on'


KEYS = ('Load guard', 'Load guard limit', 'Load guard minutes')


LIMIT = 262144


def heavy_jobs(text, section=SECTION):
    """The heading index and active lines of the one Heavy jobs section (or another named one), excluding examples."""
    heading, active, entries, fence, comment = None, False, {}, None, False
    for index, line in enumerate(text.splitlines()):
        marker = re.match(r' {0,3}(`{3,}|~{3,})', line)
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not line[marker.end():].strip():
                fence = None
            continue
        if not comment and marker:
            fence = marker[1]
            continue
        if comment or '<!--' in line:
            # Whole lines touching an HTML comment are documentation.
            comment = line.rfind('<!--') > line.rfind('-->') if '<!--' in line else '-->' not in line
            continue
        if re.match(r'^#{1,2}[ \t]', line):
            active = line.rstrip() == section
            if active:
                if heading is not None:
                    raise ValueError('duplicate section')
                heading = index
        elif active:
            entries[index] = line.rstrip()
    if fence is not None or comment:
        raise ValueError('unclosed host config example')
    return heading, entries


def switched_off():
    return os.environ.get('FNL_LOAD_GUARD', '').lower() == 'off'


def reading(text):
    """(Load limit or None for the core-based default, seconds) when on, else None, and the 1-based line of the
    `- Load guard:` entry that decided it (None for the built-in default or a setting that cannot take effect)."""
    if switched_off():
        return None, None
    try:
        _, entries = heavy_jobs(text)
        settings, where = {}, {}
        for index, line in entries.items():
            key, _, value = line.removeprefix('- ').partition(':')
            if not line.startswith('- ') or key not in KEYS:
                continue
            if key in settings:
                raise ValueError('duplicate load guard setting')
            settings[key], where[key] = value.strip(), index + 1
        if ON not in entries.values() or settings.get('Load guard') != 'on':
            return None, where.get('Load guard') if settings.get('Load guard') == 'off' else None
        limit = float(settings['Load guard limit']) if 'Load guard limit' in settings else None
        seconds = 60 * float(settings.get('Load guard minutes', 3))
        if any(not math.isfinite(value) or value <= 0 for value in (limit, seconds) if value is not None):
            return None, None
        return (limit, seconds), where['Load guard']
    except ValueError:
        return None, None


def configuration():
    """(Load limit or None for the core-based default, seconds) when on, else None."""
    if switched_off():
        return None
    try:
        text = dr.read_data('host.md', LIMIT).decode()
    except (OSError, ValueError):
        return None
    return reading(text)[0]
