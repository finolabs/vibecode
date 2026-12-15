"""Map a request path to a file under the site root."""

import os
from urllib.parse import unquote


def handle(root, request_path):
    """Return (status, body) for a GET of `request_path` under `root`."""
    name = unquote(request_path.split("?", 1)[0]).lstrip("/") or "index.html"
    base = os.path.realpath(root)
    path = os.path.realpath(os.path.join(base, name))
    if os.path.commonpath([base, path]) != base:
        return 403, b"Forbidden"
    if not os.path.isfile(path):
        return 404, b"Not Found"
    with open(path, "rb") as handle_:
        return 200, handle_.read()
