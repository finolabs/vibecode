"""Map a request path to a file under the site root."""

import os
from urllib.parse import unquote


def handle(root, request_path):
    """Return (status, body) for a GET of `request_path` under `root`."""
    name = request_path.split("?", 1)[0].lstrip("/") or "index.html"
    if ".." in name.split("/"):
        return 403, b"Forbidden"
    path = os.path.join(root, unquote(name))
    if not os.path.isfile(path):
        return 404, b"Not Found"
    with open(path, "rb") as handle_:
        return 200, handle_.read()
