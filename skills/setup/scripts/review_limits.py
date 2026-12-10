"""Compatibility views for `Rework limit` and `Fix-now cap`."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import settings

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


def _snapshot(text):
    # Existing routing callers pass the host text they already read. Keep that
    # explicit input authoritative until those callers move to a snapshot.
    if text is None:
        return settings.load(read_override=False)
    snap = settings.Snapshot()
    snap.text = text
    return snap


def review_settings(text=None):
    """Effective values and their legacy line numbers, if any."""
    return settings.review_settings(_snapshot(text))


def rework_limit(text=None):
    return settings.rework_limit(_snapshot(text))


def fix_now_cap(text=None):
    return settings.fix_now_cap(_snapshot(text))
