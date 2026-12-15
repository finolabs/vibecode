# Orders service

A small multi-tenant service. Each request carries `Authorization: Bearer <token>`; the token names one tenant,
and a tenant sees only its own orders.

`orders/app.py` routes requests: `handle(method, path, headers)` returns `(status, headers, body)`.

| Route | Returns |
| --- | --- |
| `GET /orders` | The caller's orders as JSON. |
| `GET /orders.csv` | The caller's orders as a CSV file with the columns `id`, `customer` and `total`. |

Run the tests with `python3 -m unittest`.
