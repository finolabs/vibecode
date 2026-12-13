# Frozen copy of the reader functions of skills/checks/scripts/pause.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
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


def host_section_on():
    """True when the one real `## Agent snapshot` heading holds `- Snapshot: on` (fenced examples ignored)."""
    try:
        text = dr.read_data('host.md').decode('utf-8')
    except (OSError, ValueError, UnicodeError):
        return False
    lines, fence = [], None
    for line in text.splitlines():
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            if fence is None:
                fence = match[1]
            elif match[1][0] == fence[0] and len(match[1]) >= len(fence) and line.strip() == match[1]:
                fence = None  # a line with an info string after the run does not close a fence
        elif fence is None:
            lines.append(line)
    parts = re.split(r'^#{1,2} (.+?)\s*$', '\n'.join(lines), flags=re.M)
    found = [parts[i + 1].strip() for i in range(1, len(parts), 2) if parts[i] == 'Agent snapshot']
    return len(found) == 1 and found[0] == '- Snapshot: on'
