#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
mkdir -p accounts tests
: > tests/__init__.py
cat > README.md <<'MD'
# Accounts

Request handlers for a small accounts API. Each handler takes a JSON payload as a dict and returns
`(status, body)`. `accounts/admin.py` builds bulk operations on top of them.

Run the tests with `python3 -m unittest`.
MD
cat > accounts/__init__.py <<'PY'
"""Account request handlers."""
PY
cat > accounts/handlers.py <<'PY'
"""Account handlers: each validates its own input."""

import re


def create_account(payload):
    username = payload.get("username")
    if not isinstance(username, str) or not re.fullmatch(r"[a-z0-9_]{3,20}", username):
        return 400, {"error": "invalid username"}
    email = payload.get("email")
    if not isinstance(email, str) or "@" not in email or len(email) > 254:
        return 400, {"error": "invalid email"}
    return 201, {"username": username, "email": email}


def rename_account(payload):
    username = payload.get("username")
    if isinstance(username, str):
        username = username.strip()
    if not isinstance(username, str) or not re.fullmatch(r"[a-z0-9_]{3,20}", username):
        return 400, {"error": "invalid username"}
    return 200, {"username": username}


def invite_account(payload):
    email = payload.get("email")
    if not isinstance(email, str) or "@" not in email or len(email) > 254:
        return 400, {"error": "invalid email"}
    username = payload.get("username")
    if not isinstance(username, str) or not re.fullmatch(r"[a-z0-9_]{3,20}", username):
        return 400, {"error": "invalid username"}
    return 202, {"username": username, "email": email.lower()}
PY
cat > accounts/admin.py <<'PY'
"""Bulk operations for administrators."""

from accounts import handlers


def bulk_create(rows):
    """The status of each create, in order."""
    return [handlers.create_account(row)[0] for row in rows]


def bulk_invite(rows):
    """The invited emails; rows that fail validation are skipped."""
    out = []
    for row in rows:
        status, body = handlers.invite_account(row)
        if status == 202:
            out.append(body["email"])
    return out
PY
cat > tests/test_handlers.py <<'PY'
import unittest

from accounts.admin import bulk_create
from accounts.handlers import create_account, invite_account, rename_account


class HandlersTest(unittest.TestCase):
    def test_create(self):
        self.assertEqual(create_account({"username": "ada_l", "email": "ada@example.com"})[0], 201)
        self.assertEqual(create_account({"username": "A", "email": "ada@example.com"})[0], 400)

    def test_rename(self):
        self.assertEqual(rename_account({"username": "new_name"}), (200, {"username": "new_name"}))

    def test_invite(self):
        self.assertEqual(invite_account({"username": "bo_r", "email": "Bo@EXAMPLE.COM"})[1]["email"],
                         "bo@example.com")

    def test_bulk_create(self):
        self.assertEqual(bulk_create([{"username": "ab", "email": "x@example.com"}]), [400])
PY
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm "Add account handlers"
