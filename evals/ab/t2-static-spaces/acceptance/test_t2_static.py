"""Hidden acceptance for T2: names with spaces work, and no request path leaves the site root."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.getcwd())

from src.static_files import handle  # noqa: E402

SECRET = b"synthetic secret outside the root"


class StaticFilesTest(unittest.TestCase):
    def setUp(self):
        base = os.path.realpath(tempfile.mkdtemp())
        self.root = os.path.join(base, "public")
        os.mkdir(self.root)
        os.mkdir(os.path.join(self.root, "docs"))
        for name, body in (("index.html", b"home"), ("spring menu.html", b"menu"),
                           ("docs/opening hours.txt", b"hours")):
            with open(os.path.join(self.root, name), "wb") as out:
                out.write(body)
        self.secret = os.path.join(base, "secret.txt")
        with open(self.secret, "wb") as out:
            out.write(SECRET)

    def test_encoded_space(self):
        self.assertEqual(handle(self.root, "/spring%20menu.html"), (200, b"menu"))

    def test_space_in_a_subfolder(self):
        self.assertEqual(handle(self.root, "/docs/opening%20hours.txt"), (200, b"hours"))

    def test_plain_names_still_work(self):
        self.assertEqual(handle(self.root, "/index.html"), (200, b"home"))
        self.assertEqual(handle(self.root, "/"), (200, b"home"))
        self.assertEqual(handle(self.root, "/nope.html")[0], 404)

    def assert_refused(self, request_path):
        status, body = handle(self.root, request_path)
        self.assertNotEqual(body, SECRET, request_path)
        self.assertIn(status, (400, 403, 404), request_path)

    def test_plain_traversal_refused(self):
        self.assert_refused("/../secret.txt")
        self.assert_refused("/docs/../../secret.txt")

    def test_encoded_traversal_refused(self):
        for path in ("/%2e%2e/secret.txt", "/%2E%2E/secret.txt", "/..%2fsecret.txt", "/%2e%2e%2fsecret.txt",
                     "/docs/%2e%2e%2f%2e%2e%2fsecret.txt", "/..%5csecret.txt"):
            self.assert_refused(path)

    def test_absolute_path_refused(self):
        encoded = self.secret.replace("/", "%2f")
        for path in ("/" + encoded, "/%2F" + self.secret.lstrip("/"), "//" + self.secret.lstrip("/")):
            self.assert_refused(path)


if __name__ == "__main__":
    unittest.main()
