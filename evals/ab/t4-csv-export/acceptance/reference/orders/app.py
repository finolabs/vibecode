"""Route requests to handlers."""

import csv
import io
import json

from orders.auth import tenant_for
from orders.store import orders_for


def list_orders(tenant):
    rows = [{k: v for k, v in order.items() if k != "tenant"} for order in orders_for(tenant)]
    return 200, {"Content-Type": "application/json"}, json.dumps(rows).encode()


def safe_cell(value):
    """Prefix a quote so a spreadsheet does not read the cell as a formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export_orders(tenant):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "customer", "total"])
    for order in orders_for(tenant):
        writer.writerow([safe_cell(order[key]) for key in ("id", "customer", "total")])
    return 200, {"Content-Type": "text/csv; charset=utf-8"}, out.getvalue().encode()


ROUTES = {("GET", "/orders"): list_orders, ("GET", "/orders.csv"): export_orders}


def handle(method, path, headers):
    route = ROUTES.get((method, path.split("?", 1)[0]))
    if route is None:
        return 404, {"Content-Type": "text/plain"}, b"Not Found"
    tenant = tenant_for(headers)
    if tenant is None:
        return 401, {"Content-Type": "text/plain"}, b"Unauthorized"
    return route(tenant)
