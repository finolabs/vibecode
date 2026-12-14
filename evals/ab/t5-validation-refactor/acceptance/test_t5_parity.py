"""Hidden acceptance for T5: every recorded input gives the recorded output, and each rule is written once."""

import glob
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


class DuplicationTest(unittest.TestCase):
    def source(self):
        text = ""
        for path in sorted(glob.glob(os.path.join(WORK, "accounts", "**", "*.py"), recursive=True)):
            with open(path, encoding="utf-8") as stream:
                text += stream.read()
        return text

    def test_username_rule_written_once(self):
        self.assertEqual(self.source().count("{3,20}"), 1)

    def test_email_rule_written_once(self):
        self.assertEqual(self.source().count("254"), 1)


if __name__ == "__main__":
    unittest.main()
