#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
mkdir -p linkcheck tests
: > tests/__init__.py
cat > README.md <<'MD'
# linkcheck

A small command line tool that checks a list of URLs and prints the status of each.

    python3 -m linkcheck urls.txt --config linkcheck.ini

## Configuration

The config file is an INI file with one `[linkcheck]` section. Every setting is optional.

| Setting | Default | Meaning |
| --- | --- | --- |
| `timeout` | `10` | Seconds to wait for each request. A positive integer. |
| `retries` | `2` | Extra attempts after a failed request. Zero or a positive integer. |

Run the tests with `python3 -m unittest`.
MD
cat > linkcheck.example.ini <<'INI'
[linkcheck]
timeout = 10
retries = 2
INI
cat > linkcheck/__init__.py <<'PY'
"""Check a list of URLs."""
PY
cat > linkcheck/config.py <<'PY'
"""Read the `[linkcheck]` section of an INI config file."""

import configparser
from dataclasses import dataclass

SECTION = "linkcheck"


class ConfigError(ValueError):
    """The config file holds a value the tool cannot use."""


@dataclass(frozen=True)
class Config:
    timeout: int = 10
    retries: int = 2


def _integer(section, key, default, minimum):
    raw = section.get(key)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{key} must be an integer, got {raw!r}") from None
    if value < minimum:
        raise ConfigError(f"{key} must be at least {minimum}, got {value}")
    return value


def load_config(path=None):
    """The config from `path`, or the defaults when no path is given."""
    if path is None:
        return Config()
    parser = configparser.ConfigParser()
    with open(path, encoding="utf-8") as stream:
        parser.read_file(stream)
    section = parser[SECTION] if parser.has_section(SECTION) else {}
    return Config(
        timeout=_integer(section, "timeout", Config.timeout, 1),
        retries=_integer(section, "retries", Config.retries, 0),
    )
PY
cat > linkcheck/check.py <<'PY'
"""Check URLs with a fetch function, honoring the config."""


def check_all(urls, config, fetch):
    """[(url, status)] for each URL; `fetch(url, timeout)` returns a status code or raises OSError."""
    results = []
    for url in urls:
        status = None
        for _ in range(config.retries + 1):
            try:
                status = fetch(url, config.timeout)
                break
            except OSError:
                continue
        results.append((url, status))
    return results
PY
cat > linkcheck/__main__.py <<'PY'
import argparse
import urllib.request

from linkcheck.check import check_all
from linkcheck.config import load_config


def fetch(url, timeout):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status


def main():
    parser = argparse.ArgumentParser(prog="linkcheck")
    parser.add_argument("urls")
    parser.add_argument("--config")
    args = parser.parse_args()
    with open(args.urls, encoding="utf-8") as stream:
        urls = [line.strip() for line in stream if line.strip()]
    for url, status in check_all(urls, load_config(args.config), fetch):
        print(f"{status or 'error'} {url}")


if __name__ == "__main__":
    main()
PY
cat > tests/test_config.py <<'PY'
import os
import tempfile
import unittest

from linkcheck.config import Config, ConfigError, load_config


def write(text):
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "linkcheck.ini")
    with open(path, "w", encoding="utf-8") as out:
        out.write(text)
    return path


class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(load_config(), Config(timeout=10, retries=2))

    def test_override(self):
        self.assertEqual(load_config(write("[linkcheck]\ntimeout = 3\n")).timeout, 3)

    def test_invalid(self):
        with self.assertRaises(ConfigError):
            load_config(write("[linkcheck]\nretries = -1\n"))
PY
cat > tests/test_check.py <<'PY'
import unittest

from linkcheck.check import check_all
from linkcheck.config import Config


class CheckTest(unittest.TestCase):
    def test_retries_then_gives_up(self):
        calls = []

        def fetch(url, timeout):
            calls.append(url)
            raise OSError("down")

        self.assertEqual(check_all(["u1"], Config(retries=1), fetch), [("u1", None)])
        self.assertEqual(len(calls), 2)
PY
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm "Add linkcheck"
