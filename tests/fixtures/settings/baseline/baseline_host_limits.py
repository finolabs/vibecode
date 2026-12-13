# Frozen copy of the reader functions of skills/checks/scripts/host_limits.py at dev/v0.4.0 (858eea53), with the
# light slots and light load of 669ab335, the last change to its own reader before it read through settings.py.
# Test fixture for tests/test_settings_parity.py (docs/specs/settings-file.md part 8.3); not imported by product code.
# The unit test memory default follows the product (0.5 to 1.5 on 12/12/2026, from the measured peak in release-0.4.0.md F3).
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


HEAVY_DEFAULTS = {'load': 25.0, 'memory_gb': 4.0, 'unit_test_memory_gb': 1.5, 'unit_test_ceiling_gb': 2.0,
                  'wait_minutes': 40.0, 'max_minutes': 90.0,
                  'memory_window_seconds': 60.0, 'swapout_mb_per_second': 5.0, 'light_slots': 3, 'light_load': 15.0}
BOUNDS = {'load': (1.0, 256.0), 'memory_gb': (0.0, 64.0), 'unit_test_memory_gb': (0.125, 4.0), 'unit_test_ceiling_gb': (0.125, 4.0),
          'wait_minutes': (1.0, 720.0), 'max_minutes': (1.0, 720.0), 'memory_window_seconds': (1.0, 900.0),
          'swapout_mb_per_second': (0.0, 10000.0), 'light_slots': (1, 6)}
HEAVY_KEYS = {'Load limit': 'load', 'Memory minimum GB': 'memory_gb', 'Unit test memory minimum GB': 'unit_test_memory_gb',
              'Unit test memory ceiling GB': 'unit_test_ceiling_gb', 'Wait cap minutes': 'wait_minutes', 'Max job minutes': 'max_minutes',
              'Memory window seconds': 'memory_window_seconds', 'Swap-out limit MB per second': 'swapout_mb_per_second',
              'Light slots': 'light_slots', 'Light load': 'light_load'}
KEY_LINE = re.compile(r'(?:- )?(%s): (\d{1,15}(?:\.\d{1,15})?)' % '|'.join(re.escape(key) for key in HEAVY_KEYS))
# Every key but `Light load` keeps the short grammar; `Light load` takes any positive number (docs/specs/heavy-jobs.md).
SHORT_VALUE = re.compile(r'\d{1,6}(?:\.\d{1,3})?')


def heavy_limits(text):
    """Effective values and line numbers in the canonical Heavy jobs section."""
    values, lines = dict(HEAVY_DEFAULTS), {}
    in_section = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('## '):
            in_section = line.strip() == '## Heavy jobs'
            continue
        if not in_section:
            continue
        match = KEY_LINE.fullmatch(line.strip())
        if match:
            key, value = HEAVY_KEYS[match[1]], float(match[2])
            if key == 'light_load':
                if value > 0:
                    values[key], lines[key] = value, number
                continue
            if not SHORT_VALUE.fullmatch(match[2]):
                continue
            if key == 'light_slots':
                if value != int(value):
                    continue
                value = int(value)
            if BOUNDS[key][0] <= value <= BOUNDS[key][1]:
                values[key], lines[key] = value, number
    return values, lines
