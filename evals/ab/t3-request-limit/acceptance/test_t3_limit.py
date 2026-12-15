"""Hidden acceptance for T3: default, override, invalid values and the documentation line."""

import os
import re
import sys
import tempfile
import unittest

WORK = os.getcwd()
sys.path.insert(0, WORK)

from linkcheck.check import check_all  # noqa: E402
from linkcheck.config import ConfigError, load_config  # noqa: E402


def write(text):
    path = os.path.join(tempfile.mkdtemp(), "linkcheck.ini")
    with open(path, "w", encoding="utf-8") as out:
        out.write(text)
    return path


class RequestLimitTest(unittest.TestCase):
    def test_default(self):
        self.assertEqual(load_config().request_limit, 60)
        self.assertEqual(load_config(write("[linkcheck]\ntimeout = 3\n")).request_limit, 60)

    def test_override(self):
        config = load_config(write("[linkcheck]\nrequest_limit = 3\nretries = 1\n"))
        self.assertEqual(config.request_limit, 3)
        calls = []

        def fetch(url, timeout):
            calls.append(url)
            if url == "u1":
                raise OSError("down")
            return 200

        results = check_all(["u1", "u2", "u3"], config, fetch)
        self.assertEqual(len(calls), 3)
        self.assertEqual(results, [("u1", None), ("u2", 200), ("u3", None)])

    def test_invalid(self):
        for value in ("0", "-2", "many", "1.5"):
            with self.assertRaises(ConfigError):
                load_config(write(f"[linkcheck]\nrequest_limit = {value}\n"))

    def test_existing_settings_unchanged(self):
        config = load_config(write("[linkcheck]\ntimeout = 4\nretries = 0\n"))
        self.assertEqual((config.timeout, config.retries), (4, 0))

    def test_documented(self):
        with open(os.path.join(WORK, "README.md"), encoding="utf-8") as stream:
            lines = [line for line in stream if "request_limit" in line]
        self.assertTrue(lines, "README.md does not mention request_limit")
        self.assertTrue(any(re.search(r"\b60\b", line) for line in lines), "the default is not documented")


if __name__ == "__main__":
    unittest.main()
