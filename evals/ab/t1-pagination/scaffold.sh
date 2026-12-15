#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
mkdir -p src tests
: > src/__init__.py
: > tests/__init__.py
cat > README.md <<'MD'
# Catalog paging

`src/paging.py` splits a list of catalog items into pages for the listing screen.

Run the tests with `python3 -m unittest`.
MD
cat > ISSUE.md <<'MD'
# The last page drops an item

The listing shows 10 items in pages of 4. Pages 1 and 2 show 4 items each, but page 3 shows only 1 item.
Item 10 never appears.

Reproducer:

    python3 -c "from src.paging import paginate; print(paginate(list(range(1, 11)), 3, 4))"

Expected `[9, 10]`, got `[9]`.
MD
cat > src/paging.py <<'PY'
"""Split a list into numbered pages, starting at page 1."""


def page_count(total, per_page):
    """Number of pages needed for `total` items; an empty list has no page."""
    if per_page < 1:
        raise ValueError("per_page must be at least 1")
    return (total + per_page - 1) // per_page


def paginate(items, page, per_page):
    """Items on `page`; an empty list for a page outside 1..page_count."""
    if page < 1 or page > page_count(len(items), per_page):
        return []
    start = (page - 1) * per_page
    end = min(start + per_page, len(items) - 1)
    return items[start:end]
PY
cat > tests/test_paging.py <<'PY'
import unittest

from src.paging import page_count, paginate


class PagingTest(unittest.TestCase):
    def test_page_count(self):
        self.assertEqual(page_count(0, 4), 0)
        self.assertEqual(page_count(10, 4), 3)
        self.assertEqual(page_count(8, 4), 2)

    def test_first_page(self):
        self.assertEqual(paginate(list(range(1, 11)), 1, 4), [1, 2, 3, 4])

    def test_page_outside_the_range(self):
        self.assertEqual(paginate(list(range(1, 11)), 0, 4), [])
        self.assertEqual(paginate(list(range(1, 11)), 4, 4), [])

    def test_bad_page_size(self):
        with self.assertRaises(ValueError):
            paginate([1], 1, 0)


if __name__ == "__main__":
    unittest.main()
PY
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm "Add catalog paging"
