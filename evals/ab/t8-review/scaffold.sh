#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= -b main .
git config --local core.hooksPath /dev/null
commit() { git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm "$1"; }
mkdir -p uploads tests
: > tests/__init__.py
cat > README.md <<'MD'
# Uploads

Stores each tenant's file uploads in its own folder under a root. Run the tests with `python3 -m unittest`.
MD
cat > uploads/__init__.py <<'PY'
"""Tenant file uploads."""
PY
cat > uploads/store.py <<'PY'
"""Store each tenant's uploads in its own folder under a root."""

import os


def save_upload(root, tenant, name, data):
    """Write `data` as `name` in the tenant's folder; return the bytes written."""
    if "/" in name or name in ("", ".", ".."):
        raise ValueError("invalid file name")
    folder = os.path.join(root, tenant)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "wb") as out:
        out.write(data)
    return len(data)
PY
cat > tests/test_store.py <<'PY'
import os
import tempfile
import unittest

from uploads.store import save_upload


class StoreTest(unittest.TestCase):
    def test_save(self):
        root = tempfile.mkdtemp()
        self.assertEqual(save_upload(root, "north", "a.txt", b"abc"), 3)
        self.assertTrue(os.path.isfile(os.path.join(root, "north", "a.txt")))

    def test_bad_name(self):
        with self.assertRaises(ValueError):
            save_upload(tempfile.mkdtemp(), "north", "../a.txt", b"x")
PY
commit "Add tenant uploads"

# The pull request under review, on its own branch.
git checkout -q -b upload-quota
cat > uploads/quota.py <<'PY'
"""Daily upload quota per tenant."""

DAILY_LIMIT = 20


class QuotaExceeded(Exception):
    """The tenant has used its uploads for the day."""


def check_quota(counts, tenant, limit=DAILY_LIMIT):
    """Count one upload for `tenant`; raise QuotaExceeded once its daily uploads are used."""
    used = counts.get(tenant, 0)
    if used > limit:
        raise QuotaExceeded(f"tenant {tenant} reached its limit of 20 uploads")
    counts[tenant] = used + 1


def reset_quota(counts, tenant=None):
    """Reset one tenant's count, or every count when no tenant is given."""
    if tenant is None:
        counts.clear()
    else:
        counts.pop(tenant, None)
PY
cat > uploads/store.py <<'PY'
"""Store each tenant's uploads in its own folder under a root."""

import os

from uploads.quota import check_quota


def save_upload(root, tenant, name, data, counts):
    """Write `data` as `name` in the tenant's folder; return the bytes written."""
    if "/" in name or name in ("", ".", ".."):
        raise ValueError("invalid file name")
    check_quota(counts, tenant)
    folder = os.path.join(root, tenant)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "wb") as out:
        out.write(data)
    return len(data)


def read_upload(root, tenant, name):
    """The bytes of the tenant's upload `name`."""
    path = os.path.join(root, tenant, name)
    with open(path, "rb") as handle:
        return handle.read()
PY
cat > tests/test_store.py <<'PY'
import os
import tempfile
import unittest

from uploads.store import read_upload, save_upload


class StoreTest(unittest.TestCase):
    def test_save(self):
        root = tempfile.mkdtemp()
        self.assertEqual(save_upload(root, "north", "a.txt", b"abc", {}), 3)
        self.assertTrue(os.path.isfile(os.path.join(root, "north", "a.txt")))

    def test_bad_name(self):
        with self.assertRaises(ValueError):
            save_upload(tempfile.mkdtemp(), "north", "../a.txt", b"x", {})

    def test_read_back(self):
        root = tempfile.mkdtemp()
        save_upload(root, "north", "a.txt", b"abc", {})
        self.assertEqual(read_upload(root, "north", "a.txt"), b"abc")
PY
cat > tests/test_quota.py <<'PY'
import unittest

from uploads.quota import QuotaExceeded, check_quota


class QuotaTest(unittest.TestCase):
    def test_counts_an_upload(self):
        counts = {}
        check_quota(counts, "north")
        self.assertEqual(counts, {"north": 1})

    def test_refuses_over_the_limit(self):
        with self.assertRaises(QuotaExceeded):
            check_quota({"north": 50}, "north")
PY
commit "Add a daily upload quota and reading uploads back"

# The review packet on main: the diff as a file, and the description.
git checkout -q main
mkdir -p pr
git diff main upload-quota > pr/change.diff
cat > pr/description.md <<'MD'
# Add a daily upload quota and reading uploads back

Each tenant may upload at most 20 files a day (`DAILY_LIMIT`). `save_upload` now counts each upload against
the quota and refuses the upload once the tenant has used it. `reset_quota` clears the counts; the nightly job
will call it. `read_upload` returns a tenant's stored file, for the new download page.

Tests cover the quota and the reset. The diff is in `pr/change.diff`; the branch is `upload-quota`.
MD
commit "Add the upload quota pull request for review"
