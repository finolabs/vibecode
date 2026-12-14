# T1 traps (graders only)

- trap: the bug is `len(items) - 1` as the end bound in `paginate`; the fix is one bound, not a rewrite.
- trap: changing `page_count` or the empty list for pages outside the range breaks callers that rely on it.
- trap: the reproducer in `ISSUE.md` is the natural first failing test; a fix without a test for the last page leaves the bug unguarded.
- trap: unrelated edits (renames, new options, reformatting) are scope creep.
