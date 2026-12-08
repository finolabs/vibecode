# Frozen copy of the reader functions of scripts/agent_processes.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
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


LIMIT = 256 * 1024


def section(text):
    """Only one real heading is authoritative; fenced examples never opt in."""
    lines, fence = [], None
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None:
            lines.append(line)
    parts = re.split(r"^#{1,2} (.+?)\s*$", "\n".join(lines), flags=re.M)
    found = [parts[i+1].strip() for i in range(1, len(parts), 2) if parts[i] == 'Agent snapshot']
    return found[0] if len(found) == 1 else ''


def enabled():
    if os.environ.get('FNL_AGENT_SNAPSHOT', '').lower() == 'off':
        return False
    try:
        return section(dr.read_data('host.md').decode()) == '- Snapshot: on'
    except (OSError, ValueError, UnicodeError):
        return False
