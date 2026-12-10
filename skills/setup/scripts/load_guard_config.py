"""The one reader of the optional load guard settings in the canonical host config."""
import os
import re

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


def reading(text=None):
    """The effective load guard and, in the legacy view, the 1-based line that decided it."""
    from settings import Snapshot, load_guard_reading
    return load_guard_reading(Snapshot(text) if text is not None else None)


def configuration():
    """(Load limit or None for the core-based default, seconds) when on, else None."""
    from settings import load_guard
    return load_guard()
