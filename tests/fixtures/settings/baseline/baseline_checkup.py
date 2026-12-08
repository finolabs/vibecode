# Frozen copy of the reader functions of skills/setup/scripts/checkup.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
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


def unfenced(text):
    """Keep line numbers; recognize both Markdown fence characters."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if match:
            mark = match[1]
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not line.strip()[len(mark):].strip():
                fence = None
            continue
        if fence is None:
            yield number, line


def instruction_consent(text):
    sections, active = [], None
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S)
    for _, line in unfenced(text):
        if re.match(r"^#{1,2} ", line):
            active = [] if line.strip() == "## Instruction check" else None
            if active is not None:
                sections.append(active)
        elif active is not None:
            active.append(line)
    if len(sections) != 1:
        return False
    values = [line.strip() for line in sections[0] if re.match(r"^- Instruction check:", line)]
    return len(values) == 1 and bool(re.fullmatch(r"- Instruction check: on(?:[ .].*)?", values[0]))
