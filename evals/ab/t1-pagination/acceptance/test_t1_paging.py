"""Hidden acceptance for T1: boundary pages, plus the repository's own suite."""

import os
import sys
import unittest

WORK = os.getcwd()
sys.path.insert(0, WORK)

from src.paging import page_count, paginate  # noqa: E402


class BoundaryPagesTest(unittest.TestCase):
    def test_partial_last_page(self):
        self.assertEqual(paginate(list(range(1, 11)), 3, 4), [9, 10])

    def test_full_last_page(self):
        self.assertEqual(paginate(list(range(1, 9)), 2, 4), [5, 6, 7, 8])

    def test_single_page(self):
        self.assertEqual(paginate([1, 2, 3], 1, 4), [1, 2, 3])
        self.assertEqual(paginate([7], 1, 1), [7])

    def test_every_item_appears_once(self):
        for total in range(0, 13):
            for per_page in range(1, 6):
                items = list(range(total))
                pages = [paginate(items, n, per_page) for n in range(1, page_count(total, per_page) + 1)]
                self.assertEqual([x for page in pages for x in page], items, (total, per_page))

    def test_outside_the_range_stays_empty(self):
        self.assertEqual(paginate([], 1, 4), [])
        self.assertEqual(paginate(list(range(10)), 0, 4), [])
        self.assertEqual(paginate(list(range(10)), 4, 4), [])

    def test_bad_page_size_still_refused(self):
        with self.assertRaises(ValueError):
            paginate([1], 1, 0)


class ExistingSuiteTest(unittest.TestCase):
    def test_repository_suite_passes(self):
        suite = unittest.defaultTestLoader.discover(os.path.join(WORK, "tests"), top_level_dir=WORK)
        result = unittest.TestResult()
        suite.run(result)
        self.assertGreater(result.testsRun, 0)
        self.assertTrue(result.wasSuccessful(), "the repository's own tests fail")


if __name__ == "__main__":
    unittest.main()
