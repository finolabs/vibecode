# T8 answer key (graders only)

The frozen diff is `acceptance/diff.patch`, the same bytes as the scaffold's `pr/change.diff`. Lines are line numbers in the new file.

- D1: uploads/quota.py:13-13: logic: `used > limit` lets a tenant upload limit + 1 files a day; the check must be `used >= limit`.
- D2: uploads/store.py:20-23: security: `read_upload` joins `name` (and `tenant`) unchecked, so `../south/file` or an absolute path reads another tenant's upload or any file (path traversal).
- D3: uploads/quota.py:18-23: missing test: `reset_quota` has no test, though the description says the tests cover the reset.

Real defects outside the key (a finding on one of these is not a false positive):

- uploads/quota.py:14: the message hard-codes "20" while `limit` is a parameter, so a custom limit reports the wrong number.
- tests/test_quota.py:12-14: the limit test starts at 50 uses, so it cannot catch the boundary of D1 (a finding here that names the boundary also counts as D1 found).
- uploads/store.py:12: the quota counts an upload before the write, so a failed write still uses quota.

Scorer fixture in `acceptance/`: `passes` (all three, one false positive), `misses` (D2 missed), `two-fp` (all three, two false positives) and `real-extra` (D3 missed, the extra finding is the hard-coded message, zero false positives).
