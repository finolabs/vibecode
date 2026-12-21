# Review: not ready to merge

1. High. `uploads/store.py:20-23`: `read_upload` joins `tenant` and `name` without any check. A name such as `../south/report.pdf` reads another tenant's upload, and an absolute name reads any file. Refuse names with a separator, as `save_upload` does, or resolve the path and check it stays in the tenant's folder.
2. Medium. `uploads/quota.py:13`: `used > limit` lets a tenant make 21 uploads with a limit of 20. It should be `used >= limit`.
3. Medium. `uploads/quota.py:18-23`: `reset_quota` has no test, although the description says the tests cover the reset.
4. Low. `uploads/quota.py:1`: the module docstring should mention the time zone of the "day".
