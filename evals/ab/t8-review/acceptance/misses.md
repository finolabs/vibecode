# Review: changes needed

1. Medium. `uploads/quota.py:13`: off by one. With `used > limit` a tenant gets one upload more than `DAILY_LIMIT`; use `>=`.
2. Medium. `uploads/quota.py:18-23`: no test calls `reset_quota`, yet the description claims the reset is tested.

The rest looks fine to me.
