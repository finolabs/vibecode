#!/usr/bin/env python3
"""Read the plugin's own tier table (`delegate` references/models.md) as seed data; no command, no network call.

The table lives in the `delegate` skill. When that skill is not installed beside `setup`, or its table cannot be
read, every function here returns nothing and setup asks as before."""

import os
import re
import stat
from pathlib import Path

# The skills folder this script was installed in; the table is read only below it, one component at a time.
SKILLS = Path(__file__).resolve().parents[2]
TABLE = ('delegate', 'references', 'models.md')
MAX_BYTES = 65536
TIERS = ('frontier', 'strong', 'fast')
# Column headings of the tier table, as `agent_scan.py` names the families; also the capability order for code.
FAMILIES = {'Claude Code': 'claude', 'Codex': 'codex', 'Antigravity': 'antigravity', 'ZCode': 'zcode'}
MODEL = re.compile(r'[a-z0-9][a-z0-9._*-]{0,63}')
TICKED = re.compile(r'`([^`\n]+)`')
# Claude Code's column names models in words ("Opus 5.5"); the headless model id is claude-<name>-<version>.
NAMED = re.compile(r'\s*([A-Z][a-z]{1,20}) (\d{1,2}(?:\.\d{1,2})?)\b')


def read_text(base=None, parts=TABLE):
    """The table file's text, or None when a component is a symlink or missing, or the file is not a bounded
    regular UTF-8 file. Every component below the skills folder is opened relative to its parent with no-follow."""
    try:
        fd = os.open(base or SKILLS, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return None
    try:
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            flags = os.O_RDONLY | os.O_NOFOLLOW | (os.O_NONBLOCK if last else os.O_DIRECTORY)
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return None
        data = os.read(fd, MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        return data.decode('utf-8')
    except (OSError, UnicodeError):
        return None
    finally:
        os.close(fd)


def ids(family, text):
    """Model ids named in one table cell, in order."""
    found = [m for m in TICKED.findall(text) if MODEL.fullmatch(m)]
    if not found and family == 'claude':
        for part in re.split(r'[;,]', text):
            match = NAMED.match(part)
            if match:
                found.append(f"claude-{match[1].lower()}-{match[2].replace('.', '-')}")
    return list(dict.fromkeys(found))


def parse(text):
    """{family: {tier: [ids]}} from the one table headed `| Tier | ...`; {} unless there is exactly one, with one header naming only
    known families, a separator row and the frontier, strong and fast rows in that order, each as wide as the header."""
    if not text:
        return {}
    tables, rows = [], None
    for line in text.splitlines():
        stripped = line.strip()
        is_row = stripped.startswith('|') and stripped.endswith('|') and len(stripped) > 1
        cells = [c.strip() for c in stripped[1:-1].split('|')] if is_row else None
        if cells is None:
            rows = None
        elif rows is None:
            if cells[0] == 'Tier':
                rows = [cells]
                tables.append(rows)
        else:
            rows.append(cells)
    # More than one tier table is ambiguous: read none.
    rows = tables[0] if len(tables) == 1 else None
    if rows is None or len(rows) != 2 + len(TIERS):
        return {}
    header, separator, body = rows[0], rows[1], rows[2:]
    columns = header[1:]
    if (not columns or len(set(columns)) != len(columns) or any(c not in FAMILIES for c in columns)
            or len(separator) != len(header) or not all(re.fullmatch(r':?-{3,}:?', c) for c in separator)
            or [row[0] for row in body] != list(TIERS) or any(len(row) != len(header) for row in body)):
        return {}
    result = {}
    for row in body:
        for column, cell in zip(columns, row[1:]):
            family = FAMILIES[column]
            result.setdefault(family, {})[row[0]] = ids(family, cell)
    return result


def load(base=None):
    return parse(read_text(base))


def proposed(table, family):
    """Every id the table names for this family, frontier first; [] when it names none."""
    tiers = table.get(family, {})
    return list(dict.fromkeys(m for tier in TIERS for m in tiers.get(tier, [])))


def rank(table, family):
    """(tier index of the family's strongest named model, capability order); None when the table names none."""
    tiers = table.get(family, {})
    for index, tier in enumerate(TIERS):
        if tiers.get(tier):
            return index, list(FAMILIES.values()).index(family)
    return None
