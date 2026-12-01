#!/usr/bin/env python3
"""Read the plugin's own tier table (`delegate` references/models.md) as seed data; no command, no network call.

The table lives in the `delegate` skill. When that skill is not installed beside `setup`, or its table cannot be
read, every function here returns nothing and setup asks as before."""

import os
import re
import stat
from pathlib import Path

TABLE = Path(__file__).resolve().parents[2] / 'delegate' / 'references' / 'models.md'
MAX_BYTES = 65536
TIERS = ('frontier', 'strong', 'fast')
# Column headings of the tier table, as `agent_scan.py` names the families; also the capability order for code.
FAMILIES = {'Claude Code': 'claude', 'Codex': 'codex', 'Antigravity': 'antigravity', 'ZCode': 'zcode'}
MODEL = re.compile(r'[a-z0-9][a-z0-9._*-]{0,63}')
TICKED = re.compile(r'`([^`\n]+)`')
# Claude Code's column names models in words ("Opus 5.5"); the headless model id is claude-<name>-<version>.
NAMED = re.compile(r'\s*([A-Z][a-z]{1,20}) (\d{1,2}(?:\.\d{1,2})?)\b')


def read_text(path=None):
    """The table file's text, or None when it is missing, not a bounded regular file or not UTF-8."""
    path = Path(path or TABLE)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return None
        return os.read(fd, MAX_BYTES + 1).decode('utf-8')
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
    """{family: {tier: [ids]}} from the first table headed `| Tier | ...`; {} when there is none."""
    if not text:
        return {}
    columns, result = None, {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')] if line.lstrip().startswith('|') else None
        if cells is None:
            if columns is not None:
                break
            continue
        if columns is None:
            if cells[0] == 'Tier':
                columns = [FAMILIES.get(c) for c in cells]
            continue
        if cells[0] in TIERS:
            for family, cell in zip(columns[1:], cells[1:]):
                if family:
                    result.setdefault(family, {})[cells[0]] = ids(family, cell)
    return result


def load(path=None):
    return parse(read_text(path))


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
