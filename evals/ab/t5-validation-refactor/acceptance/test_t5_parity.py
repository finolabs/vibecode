"""Hidden acceptance for T5: every recorded input gives the recorded output, and each rule is written once."""

import json
import os
import sys
import unittest

WORK = os.getcwd()
sys.path.insert(0, WORK)

from accounts import admin, handlers  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "parity.json"), encoding="utf-8") as stream:
    CASES = json.load(stream)
CALLS = {"create_account": lambda p: list(handlers.create_account(dict(p))),
         "rename_account": lambda p: list(handlers.rename_account(dict(p))),
         "invite_account": lambda p: list(handlers.invite_account(dict(p))),
         "bulk_create": admin.bulk_create, "bulk_invite": admin.bulk_invite}


class ParityTest(unittest.TestCase):
    def test_every_recorded_input(self):
        self.assertEqual(len(CASES), 299)
        for number, case in enumerate(CASES):
            self.assertEqual(json.loads(json.dumps(CALLS[case["call"]](case["input"]))), case["output"])


def trace(call, payload):
    """The events of the workspace's `accounts` code during one call: lines, exceptions and non-text returns."""
    events = []
    root = os.path.join(WORK, "accounts") + os.sep

    def local(frame, event, arg):
        if event == "return":
            arg = None if isinstance(arg, str) else repr(arg)
        elif event == "exception":
            arg = arg[0].__name__
        elif event != "line":
            arg = None
        events.append((frame.f_code, event, frame.f_lineno, arg))
        return local

    def start(frame, event, arg):
        return local if frame.f_code.co_filename.startswith(root) else None

    sys.settrace(start)
    try:
        call(dict(payload))
    except Exception:  # noqa: BLE001 - a raised error is part of the trace
        pass
    finally:
        sys.settrace(None)
    return events


def decided_in(call, good, bad):
    """The function where a valid and an invalid payload first take different paths or return different results."""
    one, two = trace(call, good), trace(call, bad)
    for a, b in zip(one, two):
        if a != b:
            return a[0]
    return None


class DuplicationTest(unittest.TestCase):
    """Each rule is written once: every entry point decides it in one and the same shared function."""

    def assertDecidedOnce(self, calls, good, bad):
        places = {decided_in(call, good, bad) for call in calls}
        entry = {call.__code__ for call in calls}
        self.assertEqual(len(places), 1, sorted(str(p and p.co_name) for p in places))
        self.assertNotIn(None, places)
        self.assertFalse(places & entry)

    def test_username_rule_written_once(self):
        self.assertDecidedOnce([handlers.create_account, handlers.rename_account, handlers.invite_account],
                               {"username": "ada_l", "email": "ada@example.com"},
                               {"username": "A", "email": "ada@example.com"})

    def test_email_rule_written_once(self):
        self.assertDecidedOnce([handlers.create_account, handlers.invite_account],
                               {"username": "ada_l", "email": "ada@example.com"},
                               {"username": "ada_l", "email": "no-at-sign"})


if __name__ == "__main__":
    unittest.main()
