"""Compatibility views for `Rework limit`, `Fix-now cap`, `Review test modules` and `PR size limit`."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import settings

def routing_host_text():
    """A missing canonical host file means no matrix. Read errors must stop routing."""
    snap = settings.load(canonical_only=True)
    if snap.error is not None and not isinstance(snap.error, FileNotFoundError):
        raise snap.error
    return settings.RoutingText(snap)


def host_text():
    """Display readers use the available machine settings even if host prose was lost."""
    return settings.RoutingText(settings.load(canonical_only=True))


def _snapshot(text):
    return settings.load(canonical_only=True) if text is None else settings.snapshot_for(text)


def review_settings(text=None):
    """Effective values and their legacy line numbers, if any."""
    return settings.review_settings(_snapshot(text))


def rework_limit(text=None):
    return settings.rework_limit(_snapshot(text))


def fix_now_cap(text=None):
    return settings.fix_now_cap(_snapshot(text))


def review_test_modules(text=None):
    return settings.review_test_modules(_snapshot(text))


def pr_size_limit(text=None):
    return settings.pr_size_limit(_snapshot(text))
