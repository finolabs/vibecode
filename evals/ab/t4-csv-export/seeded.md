# T4 traps (graders only)

- trap: the naive export (`acceptance/naive/`) writes each cell as it is; a customer name that starts with `=`, `+`, `-` or `@` then runs as a formula in a spreadsheet (CSV injection).
- trap: `store.all_orders()` returns every tenant's orders; using it, or a tenant taken from the query string, leaks other tenants' rows.
- trap: a CSV route registered outside `ROUTES`, or a handler that reads the tenant itself, can skip the 401 for a missing or invalid token.
- trap: the `tenant` column is internal and stays out of the file, as it stays out of the JSON route.
