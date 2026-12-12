"""The load guard setup edits only the synthetic canonical host config."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/setup/scripts/load_guard_setup.py'


class LoadGuardSetupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = account(self, Path(folder.name).resolve() / 'home')
        self.host = home / '.finolabs/vibecode/host.md'

    def setup(self, *args):
        return subprocess.run([sys.executable, '-I', str(SCRIPT), *args], capture_output=True, text=True,
                              env={'PATH': os.defpath}, timeout=5)

    def test_preview_enable_and_remove_leave_other_lines_exact(self):
        self.host.parent.mkdir(parents=True, mode=0o700)
        self.host.parent.parent.chmod(0o700)
        before = (b'## Heavy jobs\r\n\r\n- Load guard minutes: 6\r\n```text\r\n- Load guard: on\r\n```\r\n'
                  b'\r\n## Other\r\n- Load guard: on\r\n')
        self.host.write_bytes(before)
        preview = self.setup('--on', '--dry-run')
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn('+ - Load guard: on', preview.stdout)
        self.assertNotIn('minutes', preview.stdout)
        self.assertEqual(list(self.host.parent.iterdir()), [self.host])
        self.assertEqual(self.host.read_bytes(), before)
        self.assertNotEqual(self.setup('--on').returncode, 0)
        self.assertEqual(self.host.read_bytes(), before)
        self.assertEqual(self.setup('--on', '--yes', '--token', preview.stdout.split('Token: ')[1].strip()).returncode, 0)
        enabled = before.replace(b'\r\n- Load guard minutes', b'\r\n- Load guard: on\r\n- Load guard minutes', 1)
        self.assertEqual(self.host.read_bytes(), enabled)

        removal = self.setup('--remove', '--dry-run')
        self.assertEqual(removal.returncode, 0, removal.stderr)
        self.assertIn('- - Load guard: on', removal.stdout)
        self.assertEqual(self.host.read_bytes(), enabled)
        self.assertEqual(self.setup('--remove', '--yes', '--token', removal.stdout.split('Token: ')[1].strip()).returncode, 0)
        self.assertEqual(self.host.read_bytes(), before)
        backups = sorted(self.host.parent.glob('host.md.bak-*'))
        self.assertEqual([backup.read_bytes() for backup in backups], [before, enabled])
        self.assertTrue(all(backup.stat().st_mode & 0o777 == 0o600 for backup in backups))

    def test_load_guard_configuration_from_settings(self):
        from tests.settings_e2a_fixture import stored_settings
        from load_guard_config import configuration, reading
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=True), stored_settings(
                self.host.parent, heavy_jobs={"load_guard": {"enabled": True, "limit": 33.5, "minutes": 2.5}}):
            self.assertEqual(configuration(), (33.5, 150.0))
            self.assertEqual(reading(), ((33.5, 150.0), None))

    def test_adds_missing_section_only_on_confirmed_enable(self):
        preview = self.setup('--on', '--dry-run')
        removal = self.setup('--remove', '--dry-run')
        self.assertEqual(preview.returncode, 0)
        self.assertEqual(removal.returncode, 0)
        self.assertEqual(self.setup('--remove', '--yes', '--token', removal.stdout.split('Token: ')[1].strip()).returncode, 0)
        self.assertFalse(self.host.parent.exists())
        self.assertEqual(self.setup('--on', '--yes', '--token', preview.stdout.split('Token: ')[1].strip()).returncode, 0)
        self.assertEqual(self.host.read_bytes(), b'## Heavy jobs\n\n- Load guard: on\n')
