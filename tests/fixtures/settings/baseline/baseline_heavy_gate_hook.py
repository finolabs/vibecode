# Frozen copy of the reader functions of scripts/heavy_gate_hook.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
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


def gate_on():
    """True only when the canonical host config records the gate on; any error means off."""
    sys.dont_write_bytecode = True
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import data_root
    text = data_root.read_data('host.md').decode('utf-8')
    on, patterns, in_section = False, [], False
    for line in text.splitlines():
        if line.startswith('## '):
            in_section = line.strip() == '## Heavy jobs'
            continue
        if not in_section:
            continue
        entry = line.strip()
        entry = entry[2:] if entry.startswith('- ') else entry
        if entry.startswith('Heavy-job gate:'):
            on = entry[len('Heavy-job gate:'):].strip() == 'on'
        elif entry.startswith('Heavy command:'):
            import shlex
            try:
                words = shlex.split(entry[len('Heavy command:'):])
            except ValueError:
                words = []
            if not words:
                # A pattern the user wrote but the gate cannot read: the list is uncertain, so the gate allows.
                return False, []
            patterns.append(words)
    return on, patterns
