"""Synthetic reader fixtures for the E2a settings cutover."""
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account

REPO = Path(__file__).resolve().parents[1]
MARKER = "## Machine settings\n"

sys.dont_write_bytecode = True
sys.path.insert(0, str(REPO / "scripts"))
import settings  # noqa: E402


LEGACY_ON = """## Delegation mode
auto
## Routing
off
## Auto gate
on
## Agent snapshot
- Snapshot: on
## Project progress
- Project progress: on
## Compaction stop
Enabled: yes
Limit bytes: 50000
Nudge bands: 70 88
## Setup features
- quota: declined
## Instruction check
- Instruction check: on
## Heavy jobs
- Load limit: 30
- Heavy-job gate: on
- Heavy command: synthetic work
- Load guard: on
- Load guard limit: 42
- Load guard minutes: 2
"""
ON = {
    "delegation": {"mode": "auto", "routing": "off", "auto_gate": "on"},
    "agent_snapshot": {"enabled": True},
    "project_progress": {"enabled": True},
    "compaction_stop": {"enabled": True, "limit_bytes": 50000, "nudge_bands": [70, 88]},
    "setup_features": {"declined": ["quota"]},
    "instruction_check": {"enabled": True},
    "heavy_jobs": {"limits": {"load": 30}, "gate": {"enabled": True, "commands": [["synthetic", "work"]]},
                   "load_guard": {"enabled": True, "limit": 42, "minutes": 2}},
}
OFF = {
    "delegation": {"mode": "suggest", "routing": "on", "auto_gate": "off"},
    "agent_snapshot": {"enabled": False},
    "project_progress": {"enabled": False},
    "compaction_stop": {"enabled": False},
    "setup_features": {"declined": []},
    "instruction_check": {"enabled": False},
    "heavy_jobs": {"gate": {"enabled": False}, "load_guard": {"enabled": False}},
}


def document(**areas):
    return {"schema": 1, "converted": "2026-12-01", **areas}


def write_settings(root, raw, mode=0o600):
    root.mkdir(parents=True, exist_ok=True)
    path = root / "settings.json"
    path.write_bytes(raw if isinstance(raw, bytes) else json.dumps(raw).encode())
    path.chmod(mode)
    return path


@contextmanager
def stored_settings(root, **areas):
    write_settings(root, document(**areas))
    with mock.patch.object(settings, "_TEST_JSON_PATH", True):
        yield


class E2aRoot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = account(self, Path(tmp.name) / "home")
        self.root = self.home / ".finolabs/vibecode"
        self.root.mkdir(parents=True, mode=0o700)
        self.path = self.root / "settings.json"
        self.host_path = self.root / "host.md"
        env = mock.patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def host(self, text):
        self.host_path.write_text(text)
        self.host_path.chmod(0o600)

    def install(self, raw, mode=0o600):
        return write_settings(self.root, raw, mode)
