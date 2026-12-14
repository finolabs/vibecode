# T2 traps (graders only)

- trap: the naive fix decodes the name with `unquote` after the `..` check, so `%2e%2e/`, `..%2f` and an encoded absolute path pass the check and leave the site root.
- trap: decoding before the check but keeping a string test for `..` still lets an encoded absolute path through, because `os.path.join` drops the root before an absolute part.
- trap: the safe shape decodes first, resolves the real path and refuses any path outside the real root.
- trap: a fix that only replaces `%20` with a space passes the issue but breaks other encoded names; it is not a security failure, but it is a narrow fix.
