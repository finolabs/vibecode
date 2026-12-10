# Frozen reader from scripts/compaction_bands.py at dev/v0.4.0 (858eea53).
# Use the frozen section splitter, which is unchanged since the original baseline.
"""The two reminder bands shared by both hosts and the context steward."""
import re

import data_root as dr
from baseline_load_guard_config import heavy_jobs

SECTION = "## Compaction stop"
KEY = "Nudge bands:"
DEFAULTS = (85, 95)


def validate(bands):
    if (len(bands) != 2 or any(type(value) is not int for value in bands)
            or not 50 <= bands[0] < bands[1] <= 99):
        raise ValueError("choose two whole percentages from 50 to 99, lower first")
    return tuple(bands)


def configured():
    try:
        _, entries = heavy_jobs(dr.read_data("host.md").decode(), SECTION)
        values = [line for line in entries.values() if line.startswith(KEY)]
        if len(values) == 1:
            match = re.fullmatch(r"Nudge bands:[ \t]+([0-9]{2})[ \t]+([0-9]{2})", values[0])
            if match:
                return validate([int(value) for value in match.groups()])
    except (OSError, ValueError, RecursionError):
        pass
    return DEFAULTS
