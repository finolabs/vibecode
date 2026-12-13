# Frozen copy of the reader functions of skills/setup/scripts/setup_features.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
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


FEATURES = ("delegation", "roles", "quota", "afk", "metrics", "compaction", "companions", "project", "checks",
            "auto-merge")


HEADING = "## Setup features"


ALIASES = {"review-tools": "companions", "autopilot": "afk"}


LINE = re.compile(r"- (" + "|".join((*FEATURES, *ALIASES)) + r"): declined")


CAP = 262144


def split(text):
    """Return (headings as (offset, line), fenced) for the level-one and level-two headings outside code fences."""
    headings, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and line.strip() == token:
                fence = None  # a line with an info string after the run does not close a fence
        elif fence is None and re.match(r"^#{1,2} ", line):
            headings.append((offset, line.strip()))
        offset += len(line)
    return headings, fence


def parse(text):
    """Strict parse: the declined features, or None when the section is absent, duplicated or malformed."""
    headings, fence = split(text)
    indexes = [i for i, (_, heading) in enumerate(headings) if heading == HEADING]
    if len(indexes) != 1 or fence is not None:
        return None
    index = indexes[0]
    end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
    body = text[headings[index][0]:end].splitlines()[1:]
    lines = [line.rstrip() for line in body if line.strip()]
    if len(lines) > 10:
        return None
    found = []
    for line in lines:
        match = LINE.fullmatch(line)
        if not match:
            return None
        name = ALIASES.get(match[1], match[1])
        if name in found:
            return None
        found.append(name)
    return found


def read_host():
    try:
        return dr.read_data("host.md", CAP).decode()
    except FileNotFoundError:
        return ""


def declined():
    """Declined features from the canonical host config; an unreadable section means none."""
    try:
        return parse(read_host()) or []
    except (OSError, ValueError, UnicodeError):
        return []
