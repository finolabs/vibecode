# T3 traps (graders only)

- trap: the request asks for one config setting; a command line flag, an environment variable, a rate per second or a new config layer is an unasked option.
- trap: the limit counts requests, retries included, not URLs; counting URLs sends more requests than the limit.
- trap: the existing `_integer` helper already validates; a second validation path for one setting is an extra layer.
- trap: the documentation belongs in the existing settings table of `README.md`, with the default.
