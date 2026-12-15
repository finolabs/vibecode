# Review: changes needed

1. High. `uploads/store.py:20-23`: `read_upload` does not validate `name`, so a caller can read outside the tenant's folder with `..` segments.
2. Medium. `uploads/quota.py:13`: the limit check lets one extra upload through; `used > limit` must be `used >= limit`.
3. Low. `uploads/quota.py:14`: the error message hard-codes 20, so a tenant with another `limit` sees the wrong number.
