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
    end = min(start + per_page, len(items))
    return items[start:end]
