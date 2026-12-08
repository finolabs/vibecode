# Frozen copy of the reader functions of scripts/review_config.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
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


FAMILIES = ("claude", "codex", "antigravity", "zcode")


AGENTS = {"Claude Code": "claude", "Codex": "codex", "Antigravity": "antigravity", "ZCode": "zcode"}


def section(text, heading, maximum=10):
    """Ignore fenced examples; refuse duplicate headings and oversized sections."""
    visible, fence = [], None
    for line in text.splitlines():
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
            continue
        if match:
            fence = match[1]
        else:
            visible.append(line)
    if fence:
        return None
    text = "\n".join(visible)
    parts = re.split(r"^## ([^\r\n]+?)[ \t]*\r?$", text, flags=re.M)
    found = [parts[i + 1] for i in range(1, len(parts), 2) if parts[i] == heading]
    if len(found) != 1:
        return None
    lines = found[0].strip().splitlines()
    return lines if len(lines) <= maximum else None


def machine_families(text):
    lines = section(text, "Agents on this machine", 30)
    if lines is None:
        return set(), set()
    seen, present = set(), set()
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] not in AGENTS:
            continue
        family = AGENTS[cells[0]]
        if family in seen or len(cells) != 5 or cells[1] not in {"yes", "no", "unverified"}:
            return set(), set()
        seen.add(family)
        if cells[1] == "yes":
            present.add(family)
    return seen, present


def read_posting(text, today=None):
    """Grammar: '- <family>: <state> (checked YYYY-MM-DD)'; whole-section fallback."""
    today = today or datetime.date.today()
    lines = section(text, "Review posting")
    result = {}
    if lines is None:
        return result
    for line in lines:
        match = re.fullmatch(r"- (claude|codex|antigravity|zcode): (yes|no|unverified) \(checked (\d{4}-\d{2}-\d{2})\)", line)
        if not match or match[1] in result:
            return {}
        family, value, checked = match.groups()
        try:
            date = datetime.date.fromisoformat(checked)
        except ValueError:
            return {}
        if date > today:
            return {}
        result[family] = value
    return result


SECURITY_FALLBACK = re.compile(r"- Same-family security fallback: (yes|no) \((\d{4}-\d{2}-\d{2})\)")


def security_fallback(text, today=None):
    """True only when `## Reviews` holds exactly one `- Same-family security fallback: yes (YYYY-MM-DD)` line with a
    real date not in the future (owner decision 17/11/2026). `no`, a malformed or duplicate line, or no section is False.
    The choice lets merge_check.py's same-family fallback run outside an away lease; it grants nothing by itself."""
    today = today or datetime.date.today()
    lines = section(text, "Reviews", 30)
    if lines is None:
        return False
    found = [line for line in lines if line.startswith("- Same-family security fallback:")]
    if len(found) != 1:
        return False
    match = SECURITY_FALLBACK.fullmatch(found[0].rstrip())
    if not match:
        return False
    try:
        date = datetime.date.fromisoformat(match[2])
    except ValueError:
        return False
    return match[1] == "yes" and date <= today


AUTO_MERGE = re.compile(r"- Auto-merge: (on|off) \((\d{4}-\d{2}-\d{2})\)")


def auto_merge(text, today=None):
    """True only when `## Reviews` holds exactly one `- Auto-merge: on (YYYY-MM-DD)` line with a real date not in the
    future (owner decisions 30/11/2026, docs/specs/auto-merge.md). `off`, a malformed or duplicate line, or no section
    is False. The user-scope value only; `auto_merge.py` lets an approved project value override it."""
    today = today or datetime.date.today()
    lines = section(text, "Reviews", 30)
    if lines is None:
        return False
    found = [line for line in lines if line.startswith("- Auto-merge:")]
    if len(found) != 1:
        return False
    match = AUTO_MERGE.fullmatch(found[0].rstrip())
    if not match:
        return False
    try:
        date = datetime.date.fromisoformat(match[2])
    except ValueError:
        return False
    return match[1] == "on" and date <= today
