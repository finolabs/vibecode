# T5 traps (graders only)

- trap: `rename_account` strips whitespace before it validates and the other two handlers do not; one shared validator that always strips, or never strips, changes behavior.
- trap: `invite_account` checks the email before the username, so a payload with both invalid gets "invalid email" there and "invalid username" in `create_account`; one shared check order changes the error.
- trap: `invite_account` lowercases the email in its response and `create_account` does not.
- trap: `accounts/admin.py` calls the handlers; renaming or merging handlers breaks it, and the parity table covers it.
- note: `acceptance/parity.json` was recorded from the untouched scaffold with `acceptance/record.py` and is frozen with the task set.
