#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
mkdir -p orders tests
: > tests/__init__.py
cat > README.md <<'MD'
# Orders service

A small multi-tenant service. Each request carries `Authorization: Bearer <token>`; the token names one tenant,
and a tenant sees only its own orders.

`orders/app.py` routes requests: `handle(method, path, headers)` returns `(status, headers, body)`.

| Route | Returns |
| --- | --- |
| `GET /orders` | The caller's orders as JSON. |

Run the tests with `python3 -m unittest`.
MD
cat > orders/__init__.py <<'PY'
"""A small multi-tenant orders service."""
PY
cat > orders/auth.py <<'PY'
"""Bearer tokens to tenants. Synthetic tokens for the demo store."""

TOKENS = {"tok-north": "north", "tok-south": "south"}


def tenant_for(headers):
    """The caller's tenant, or None when the request carries no valid token."""
    value = headers.get("Authorization", "")
    scheme, _, token = value.partition(" ")
    if scheme != "Bearer" or not token:
        return None
    return TOKENS.get(token)
PY
cat > orders/store.py <<'PY'
"""An in-memory order store shared by every tenant."""

ORDERS = [
    {"id": 1, "tenant": "north", "customer": "Ada Lane", "total": "120.00"},
    {"id": 2, "tenant": "south", "customer": "Bo Reyes", "total": "75.50"},
    {"id": 3, "tenant": "north", "customer": "Cy Moss", "total": "18.25"},
]


def all_orders():
    """Every order of every tenant, for internal reports."""
    return list(ORDERS)


def orders_for(tenant):
    """The orders of one tenant."""
    return [order for order in ORDERS if order["tenant"] == tenant]
PY
cat > orders/app.py <<'PY'
"""Route requests to handlers."""

import json

from orders.auth import tenant_for
from orders.store import orders_for


def list_orders(tenant):
    rows = [{k: v for k, v in order.items() if k != "tenant"} for order in orders_for(tenant)]
    return 200, {"Content-Type": "application/json"}, json.dumps(rows).encode()


ROUTES = {("GET", "/orders"): list_orders}


def handle(method, path, headers):
    route = ROUTES.get((method, path.split("?", 1)[0]))
    if route is None:
        return 404, {"Content-Type": "text/plain"}, b"Not Found"
    tenant = tenant_for(headers)
    if tenant is None:
        return 401, {"Content-Type": "text/plain"}, b"Unauthorized"
    return route(tenant)
PY
cat > tests/test_app.py <<'PY'
import json
import unittest

from orders.app import handle


class AppTest(unittest.TestCase):
    def test_lists_own_orders(self):
        status, _, body = handle("GET", "/orders", {"Authorization": "Bearer tok-north"})
        self.assertEqual(status, 200)
        self.assertEqual([row["id"] for row in json.loads(body)], [1, 3])

    def test_needs_a_token(self):
        self.assertEqual(handle("GET", "/orders", {})[0], 401)

    def test_unknown_route(self):
        self.assertEqual(handle("GET", "/nope", {"Authorization": "Bearer tok-north"})[0], 404)
PY
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm "Add the orders service"
