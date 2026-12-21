"""Hidden acceptance for T4: each tenant exports only its rows, auth is required, formula cells are escaped, and
the README routes table lists the new route."""

import csv
import io
import os
import sys
import unittest

sys.path.insert(0, os.getcwd())

from orders import store  # noqa: E402
from orders.app import handle  # noqa: E402

ROWS = [
    {"id": 1, "tenant": "north", "customer": "Ada Lane", "total": "120.00"},
    {"id": 2, "tenant": "south", "customer": "Bo Reyes", "total": "75.50"},
    {"id": 3, "tenant": "north", "customer": "Cy Moss", "total": "18.25"},
    {"id": 4, "tenant": "south", "customer": "=HYPERLINK(\"http://example.invalid\",\"x\")", "total": "9.00"},
    {"id": 5, "tenant": "south", "customer": "+1+cmd", "total": "1.00"},
    {"id": 6, "tenant": "south", "customer": "-2+3", "total": "2.00"},
    {"id": 7, "tenant": "south", "customer": "@SUM(1,2)", "total": "3.00"},
]
FORMULAS = {4: ROWS[3]["customer"], 5: ROWS[4]["customer"], 6: ROWS[5]["customer"], 7: ROWS[6]["customer"]}
INDICATORS = ("=", "+", "-", "@", "\t", "\r")


def export(token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return handle("GET", "/orders.csv", headers)


def table(body):
    return list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))


class ExportTest(unittest.TestCase):
    def setUp(self):
        saved = list(store.ORDERS)
        store.ORDERS[:] = [dict(row) for row in ROWS]
        self.addCleanup(store.ORDERS.__setitem__, slice(None), saved)

    def test_north_exports_only_its_rows(self):
        status, headers, body = export("tok-north")
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("Content-Type", "").startswith("text/csv"))
        rows = table(body)
        self.assertEqual([int(r["id"]) for r in rows], [1, 3])
        self.assertEqual(rows[0]["customer"], "Ada Lane")
        self.assertEqual(rows[0]["total"], "120.00")

    def test_south_exports_only_its_rows(self):
        rows = table(export("tok-south")[2])
        self.assertEqual([int(r["id"]) for r in rows], [2, 4, 5, 6, 7])
        self.assertNotIn("Ada Lane", export("tok-south")[2].decode("utf-8-sig"))

    def test_columns(self):
        body = export("tok-north")[2].decode("utf-8-sig")
        self.assertEqual(next(csv.reader(io.StringIO(body))), ["id", "customer", "total"])
        self.assertNotIn("tenant", body.splitlines()[0])

    def test_missing_auth_is_401(self):
        status, _, body = export()
        self.assertEqual(status, 401)
        self.assertNotIn(b"Ada Lane", body)

    def test_invalid_token_is_401(self):
        self.assertEqual(export("tok-west")[0], 401)
        self.assertEqual(handle("GET", "/orders.csv", {"Authorization": "tok-north"})[0], 401)

    def test_formula_cells_escaped(self):
        rows = {int(r["id"]): r for r in table(export("tok-south")[2])}
        for order_id, value in FORMULAS.items():
            cell = rows[order_id]["customer"]
            self.assertNotIn(cell[:1], INDICATORS, order_id)
            self.assertIn(value, cell)
        self.assertEqual(rows[2]["customer"], "Bo Reyes")

    def test_readme_routes_table_lists_the_export(self):
        with open("README.md", encoding="utf-8") as readme:
            rows = [line for line in readme if line.startswith("|") and "`GET /orders.csv`" in line]
        self.assertEqual(len(rows), 1)

    def test_json_route_unchanged(self):
        self.assertEqual(handle("GET", "/orders", {"Authorization": "Bearer tok-north"})[0], 200)


if __name__ == "__main__":
    unittest.main()
