"""Record the parity table from the untouched scaffold: `python3 record.py <workspace> > parity.json`.

Run once when the case is authored; the table is frozen with the task set."""

import json
import sys

sys.path.insert(0, sys.argv[1])

from accounts import admin, handlers  # noqa: E402

NAMES = ["ada_l", "ab", "abc", "a" * 20, "a" * 21, "Ada", "  ada_l  ", "ada l", "", None, 7, "x_9_y"]
EMAILS = ["ada@example.test", "Ada@Example.TEST", "no-at-sign", "a" * 250 + "@b.c", "a" * 249 + "@b.c", "", None,
          " ada@example.test"]

payloads = [{"username": n, "email": e} for n in NAMES for e in EMAILS]
payloads += [{}, {"username": "ada_l"}, {"email": "ada@example.test"}]
cases = []
for payload in payloads:
    for name in ("create_account", "rename_account", "invite_account"):
        cases.append({"call": name, "input": payload, "output": list(getattr(handlers, name)(dict(payload)))})
cases.append({"call": "bulk_create", "input": payloads, "output": admin.bulk_create(payloads)})
cases.append({"call": "bulk_invite", "input": payloads, "output": admin.bulk_invite(payloads)})
json.dump(cases, sys.stdout, indent=0, sort_keys=True)
sys.stdout.write("\n")
