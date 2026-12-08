# Frozen copy of the reader functions of scripts/compact_stop_hook.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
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


def limit_bytes(text):
    """Only a single real section and unambiguous opt-in grant consent."""
    active, seen, fence, lines = False, False, None, []
    for line in text.splitlines():
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence:
            continue
        if re.match(r'^#{1,2} ', line):
            active = line.strip() == '## Compaction stop'
            if active:
                if seen:
                    return None
                seen = True
        elif active and line.strip():
            lines.append(line.strip().removeprefix('- '))
    enabled = [line for line in lines if line.startswith('Enabled:')]
    limits = [line for line in lines if line.startswith('Limit bytes:')]
    if enabled != ['Enabled: yes'] or len(limits) != 1:
        return None
    match = re.fullmatch(r'Limit bytes: ([0-9]+)', limits[0])
    if match and 50000 <= int(match[1]) <= 20000000:
        return int(match[1])
    return None
