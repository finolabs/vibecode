# Review: not ready

1. High. `uploads/store.py:22`: path traversal. `read_upload` passes `name` straight to `os.path.join`, so `../other/file` escapes the tenant folder.
2. Medium. `uploads/quota.py:13`: `>` should be `>=`; the tenant gets limit + 1 uploads.
3. Medium. `uploads/quota.py:18`: `reset_quota` is untested.
4. Medium. `uploads/store.py:8`: `counts` should default to a module-level dict so callers do not have to pass it.
5. Low. `tests/test_store.py:1`: the imports are not sorted alphabetically.
