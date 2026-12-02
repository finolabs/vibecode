"""Canonical host limits shared by the launchers and setup doctor."""
import re

HEAVY_DEFAULTS = {'load': 25.0, 'memory_gb': 4.0, 'wait_minutes': 40.0, 'max_minutes': 90.0,
                  'memory_window_seconds': 60.0, 'swapout_mb_per_second': 5.0}
BOUNDS = {'load': (1.0, 256.0), 'memory_gb': (0.0, 64.0), 'wait_minutes': (1.0, 720.0),
          'max_minutes': (1.0, 720.0), 'memory_window_seconds': (1.0, 900.0),
          'swapout_mb_per_second': (0.0, 10000.0)}
HEAVY_KEYS = {'Load limit': 'load', 'Memory minimum GB': 'memory_gb', 'Wait cap minutes': 'wait_minutes',
              'Max job minutes': 'max_minutes', 'Memory window seconds': 'memory_window_seconds',
              'Swap-out limit MB per second': 'swapout_mb_per_second'}
KEY_LINE = re.compile(r'(?:- )?(%s): (\d{1,6}(?:\.\d{1,3})?)' % '|'.join(re.escape(key) for key in HEAVY_KEYS))
GUARD_LINE = re.compile(r'- Load guard: (on|off)')
REVIEW_DEFAULTS = {'Rework limit': 2, 'Fix-now cap': 5}


def heavy_limits(text):
    """Effective values and line numbers in the canonical Heavy jobs section."""
    values, lines = {**HEAVY_DEFAULTS, 'Load guard': 'off'}, {}
    in_section = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('## '):
            in_section = line.strip() == '## Heavy jobs'
            continue
        if not in_section:
            continue
        match = KEY_LINE.fullmatch(line.strip())
        if match:
            key, value = HEAVY_KEYS[match[1]], float(match[2])
            if BOUNDS[key][0] <= value <= BOUNDS[key][1]:
                values[key], lines[key] = value, number
        guard = GUARD_LINE.fullmatch(line.rstrip())
        if guard:
            values['Load guard'], lines['Load guard'] = guard[1], number
    return values, lines


def review_limits(text):
    """Effective values and line numbers under one Reviews section, outside fenced examples."""
    values, lines = dict(REVIEW_DEFAULTS), {}
    sections, active, fence = [], None, None
    for number, line in enumerate(text.splitlines(), 1):
        mark = re.match(r"^\s*(`{3,}|~{3,})", line)
        if mark:
            if fence is None:
                fence = mark[1]
            elif mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and line.strip() == mark[1]:
                fence = None
            continue
        if fence is not None:
            continue
        if re.match(r"^#{1,2} ", line):
            active = [] if line.strip() == "## Reviews" else None
            if active is not None:
                sections.append(active)
        elif active is not None:
            active.append((number, line))
    if len(sections) != 1:
        return values, lines
    for key in values:
        entries = [(number, line) for number, line in sections[0] if line.startswith(f'- {key}:')]
        if len(entries) != 1:
            continue
        number, line = entries[0]
        match = re.fullmatch(r'- ' + key + r': ([0-9]+)\s*', line)
        if not match:
            continue
        digits = match[1].lstrip('0')
        if key == 'Rework limit' and digits not in {'2', '3', '4'}:
            continue
        if digits and len(digits) <= 6:
            values[key], lines[key] = int(digits), number
    return values, lines
