"""Canonical heavy-job limits shared by the launchers and setup doctor.

`review_limits.py` is the one reader of the Reviews limits and `load_guard_config.py` of the load guard."""
from settings import HEAVY_DEFAULTS, Snapshot, heavy_limit_details, heavy_limits as _heavy_limits, light_load_limit


def heavy_limits(text=None):
    """Effective values and line numbers, or the legacy view of explicitly supplied host text."""
    return _heavy_limits(Snapshot(text) if text is not None else None)
