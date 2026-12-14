# Frozen copy of the reader functions of scripts/review_limits.py at dev/v0.4.0 (858eea53), with the review brief
# settings of cc5e6184, the last change to its own reader before it read through settings.py.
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


SETTINGS = {"Rework limit": (4, 2, 4), "Fix-now cap": (5, 0, None)}


def routing_host_text():
    """A missing canonical host file means no matrix. Read errors must stop routing."""
    try:
        return dr.read_data("host.md").decode("utf-8")
    except FileNotFoundError:
        return ""


def host_text():
    """Display and advisory limits use their defaults on an unreadable host file."""
    try:
        return routing_host_text()
    except (OSError, ValueError):
        return ""


def review_settings(text):
    """Effective values and line numbers: one valid line per setting under one `## Reviews` heading, outside fences."""
    values = {name: default for name, (default, _, _) in SETTINGS.items()}
    lines, sections, active, fence = {}, [], None, None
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
    for name, (_, minimum, maximum) in SETTINGS.items():
        key = f"- {name}:"
        entries = [(number, line) for number, line in sections[0] if line.startswith(key)]
        if len(entries) != 1:
            continue
        number, line = entries[0]
        match = re.fullmatch(re.escape(key) + r" ([0-9]+)\s*", line)
        if not match:
            continue
        try:
            limit = int(match[1])
        except ValueError:  # more digits than int() converts
            continue
        if limit >= minimum and (maximum is None or limit <= maximum):
            values[name], lines[name] = limit, number
    return values, lines


def rework_limit(text):
    return review_settings(text)[0]["Rework limit"]


def fix_now_cap(text):
    return review_settings(text)[0]["Fix-now cap"]


# The review brief's settings (docs/specs/review-scope.md C1 rule 7 and E1 item 6).
SETTINGS.update({"Review test modules": (4, 0, 20), "PR size limit": (1500, 100, None)})


def review_test_modules(text):
    return review_settings(text)[0]["Review test modules"]


def pr_size_limit(text):
    return review_settings(text)[0]["PR size limit"]
