#!/usr/bin/env python3
"""Run one shard of the script suite, as CI does: `python3 scripts/ci_shard.py <index> <count>`.

It discovers `tests/` exactly as `python3 -m unittest discover -s tests` does, splits the
test modules into <count> shards by test count (largest first, each to the lightest shard,
ties by name), and runs shard <index> (1-based). Every module lands in exactly one shard,
so the shards together are the full suite. Exit 0 when the shard passes, 1 otherwise.
"""
import os
import sys
import unittest


def module_name(suite):
    """The test module a discovered top-level suite came from, or None for an empty one."""
    for test in _tests(suite):
        if isinstance(test, unittest.loader._FailedTest):  # a module that failed to import
            return test.id().rsplit(".", 1)[1]
        return test.id().split(".", 1)[0]
    return None


def _tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _tests(item)
        else:
            yield item


def partition(suites, count):
    """Split (name, suite) pairs into `count` lists, balanced by test count."""
    shards = [[] for _ in range(count)]
    load = [0] * count
    for name, suite in sorted(suites, key=lambda pair: (-pair[1].countTestCases(), pair[0])):
        lightest = load.index(min(load))
        shards[lightest].append((name, suite))
        load[lightest] += suite.countTestCases()
    return shards


def annotate(result):
    """On GitHub Actions, name each failing test in an annotation, so a red shard can be read without its log."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    for kind, entries in (("failed", result.failures), ("error", result.errors)):
        for test, _ in entries[:10]:
            test = getattr(test, "test_case", test)  # a subtest is named by its test, never by its parameters
            print(f"::error title=Test {kind}::{test.id()}", flush=True)


def main(argv):
    if len(argv) != 2 or not all(arg.isdigit() for arg in argv) or not 1 <= int(argv[0]) <= int(argv[1]):
        print("usage: ci_shard.py <index> <count>, 1 <= index <= count", file=sys.stderr)
        return 2
    index, count = int(argv[0]), int(argv[1])
    sys.path[0] = os.getcwd()  # as `python3 -m unittest` does, so `from tests.x import ...` resolves
    discovered = unittest.defaultTestLoader.discover("tests")
    suites = [(module_name(suite), suite) for suite in discovered if module_name(suite)]
    mine = partition(suites, count)[index - 1]
    if not mine:
        print(f"shard {index} of {count}: no test modules; refusing to pass an empty shard", file=sys.stderr)
        return 1
    print(f"shard {index} of {count}: " + " ".join(name for name, _ in mine), flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(suite for _, suite in mine))
    annotate(result)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
