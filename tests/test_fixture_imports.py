"""Checkout fixtures must win over an installed package with the same name."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class FixtureImportsTest(unittest.TestCase):
    def test_discovery_uses_checkout_fixture_with_decoy_on_path(self):
        with tempfile.TemporaryDirectory() as folder:
            decoy = Path(folder) / "tests"
            decoy.mkdir()
            (decoy / "__init__.py").touch()
            (decoy / "data_root_fixture.py").write_text("account = None\n", encoding="utf-8")
            code = """
from pathlib import Path
import sys
import unittest

sys.path.insert(0, sys.argv[1])
# Mirror CI's checkout-first bootstrap before discovering just one module.
sys.path.insert(0, str(Path.cwd()))
loader = unittest.TestLoader()
loader.discover('tests', pattern='test_update_check.py')
if loader.errors:
    sys.exit('Could not import the real test module')
module = sys.modules['test_update_check']
fixture = sys.modules['tests.data_root_fixture']
if (Path(fixture.__file__).resolve() != Path('tests/data_root_fixture.py').resolve()
        or module.account is not fixture.account):
    sys.exit('The real test module did not load the checkout fixture')
"""
            child = subprocess.run(
                [sys.executable, "-I", "-c", code, folder], cwd=ROOT, env={},
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(child.returncode, 0, child.stderr)
