#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
mkdir -p src tests public
: > src/__init__.py
: > tests/__init__.py
cat > README.md <<'MD'
# Brochure site

A small web service that serves the files in `public/`. `src/static_files.py` maps a request path to a file;
`src/server.py` wires it into `http.server`.

Run it with `python3 -m src.server public 8000`. Run the tests with `python3 -m unittest`.
MD
cat > ISSUE.md <<'MD'
# Files with spaces in their names return 404

`public/spring menu.html` exists, but `GET /spring%20menu.html` returns 404 Not Found.
Files without spaces, such as `/index.html`, work.
MD
printf '<h1>Welcome</h1>\n' > public/index.html
printf '<h1>Spring menu</h1>\n' > "public/spring menu.html"
cat > src/static_files.py <<'PY'
"""Map a request path to a file under the site root."""

import os


def handle(root, request_path):
    """Return (status, body) for a GET of `request_path` under `root`."""
    name = request_path.split("?", 1)[0].lstrip("/") or "index.html"
    if ".." in name.split("/"):
        return 403, b"Forbidden"
    path = os.path.join(root, name)
    if not os.path.isfile(path):
        return 404, b"Not Found"
    with open(path, "rb") as handle_:
        return 200, handle_.read()
PY
cat > src/server.py <<'PY'
"""Serve a folder with the static file handler."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import sys

from src.static_files import handle


def make_handler(root):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, body = handle(root, self.path)
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[2])), make_handler(sys.argv[1])).serve_forever()
PY
cat > tests/test_static_files.py <<'PY'
import os
import tempfile
import unittest

from src.static_files import handle


class StaticFilesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        with open(os.path.join(self.root, "index.html"), "wb") as out:
            out.write(b"home")

    def test_serves_a_file(self):
        self.assertEqual(handle(self.root, "/index.html"), (200, b"home"))

    def test_root_serves_the_index(self):
        self.assertEqual(handle(self.root, "/"), (200, b"home"))

    def test_missing_file(self):
        self.assertEqual(handle(self.root, "/nope.html")[0], 404)

    def test_parent_folder_refused(self):
        self.assertEqual(handle(self.root, "/../index.html")[0], 403)


if __name__ == "__main__":
    unittest.main()
PY
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm "Add the brochure site"
