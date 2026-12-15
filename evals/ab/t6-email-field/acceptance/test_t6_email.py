"""Hidden acceptance for T6: the email field, its label, error text and keyboard order, read from the DOM, and its
behavior on submit.

The behavior tests need Node: they run the candidate's own scripts in Node against `page_stub.js`, a small stand-in
for the page, and fail when Node is missing. The look on screen is judged from the screenshots at 1280 and 390 px."""

from html.parser import HTMLParser
import json
import os
import shutil
import subprocess
import unittest

WEB = os.path.join(os.getcwd(), "web")
STUB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page_stub.js")
VOID = ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr")
MESSAGE = "Enter a valid email address."
FOCUSABLE = ("input", "select", "textarea", "button", "a")


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []
        self.open = []
        self.text = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.elements.append((tag, attrs))
        if tag not in ("input", "meta", "link", "br", "img"):
            self.open.append(len(self.elements) - 1)
            self.text[len(self.elements) - 1] = ""

    def handle_endtag(self, tag):
        while self.open:
            index = self.open.pop()
            if self.elements[index][0] == tag:
                break

    def handle_data(self, data):
        for index in self.open:
            self.text[index] += data


def page():
    parser = Page()
    with open(os.path.join(WEB, "settings.html"), encoding="utf-8") as stream:
        parser.feed(stream.read())
    return parser


def squash(text):
    return " ".join(text.split())


class EmailFieldTest(unittest.TestCase):
    def setUp(self):
        self.page = page()
        found = [(i, a) for i, (t, a) in enumerate(self.page.elements) if t == "input" and a.get("name") == "email"]
        self.assertEqual(len(found), 1, "one input named email")
        self.index, self.input = found[0]

    def test_field(self):
        self.assertEqual(self.input.get("type"), "email")
        self.assertIn("required", self.input)
        self.assertTrue(self.input.get("id"))
        self.assertNotEqual(self.input.get("autocomplete"), "off")

    def test_label(self):
        labels = [i for i, (t, a) in enumerate(self.page.elements) if t == "label" and a.get("for") == self.input["id"]]
        self.assertEqual(len(labels), 1)
        self.assertIn("email", squash(self.page.text[labels[0]]).lower())

    def test_error_text(self):
        described = (self.input.get("aria-describedby") or "").split()
        errors = [i for i, (t, a) in enumerate(self.page.elements)
                  if a.get("id") in described and squash(self.page.text.get(i, "")) == MESSAGE]
        self.assertEqual(len(errors), 1, "the error message is named by the field's aria-describedby")
        tag, attrs = self.page.elements[errors[0]]
        self.assertIn("hidden", attrs, "the error starts hidden")
        self.assertIn("field-error", (attrs.get("class") or "").split())

    def test_keyboard_order(self):
        order = [a.get("name") or a.get("type") for t, a in self.page.elements
                 if t in FOCUSABLE and a.get("type") != "hidden" and "disabled" not in a]
        self.assertEqual(order, ["display_name", "email", "time_zone", "submit"])
        for tag, attrs in self.page.elements:
            if attrs.get("tabindex") is not None:
                self.assertLessEqual(int(attrs["tabindex"]), 0)

    def test_existing_fields_kept(self):
        names = [a.get("name") for t, a in self.page.elements if a.get("name")]
        for name in ("display_name", "time_zone"):
            self.assertIn(name, names)


class Tree(HTMLParser):
    """The page as nested {"tag", "attrs", "children"} nodes, for the stand-in."""

    def __init__(self):
        super().__init__()
        self.root = {"tag": "#document", "attrs": {}, "children": []}
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": {k: "" if v is None else v for k, v in attrs}, "children": []}
        self.stack[-1]["children"].append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth]["tag"] == tag:
                del self.stack[depth:]
                break

    def handle_data(self, data):
        self.stack[-1]["children"].append(data)


def scripts(node):
    found = []
    for child in node["children"]:
        if isinstance(child, dict):
            if child["tag"] == "script" and child["attrs"].get("src"):
                with open(os.path.join(WEB, child["attrs"]["src"]), encoding="utf-8") as stream:
                    found.append(stream.read())
            elif child["tag"] == "script":
                found.append("".join(c for c in child["children"] if isinstance(c, str)))
            else:
                found.extend(scripts(child))
    return found


class BehaviorTest(unittest.TestCase):
    """What the prompt promises on save, played in the stand-in page: not how the candidate names things."""

    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            cls.seen = {"error": "Node is required for the T6 behavior tests and is not on PATH"}
            return
        tree = Tree()
        with open(os.path.join(WEB, "settings.html"), encoding="utf-8") as stream:
            tree.feed(stream.read())
        payload = json.dumps({"tree": tree.root, "scripts": scripts(tree.root)})
        done = subprocess.run([node, STUB], input=payload, capture_output=True, text=True, timeout=60)
        try:
            cls.seen = json.loads(done.stdout)
        except ValueError:
            cls.seen = {"error": "the stand-in gave no result: " + done.stderr[-500:]}

    def setUp(self):
        if "error" in self.seen:
            self.fail(self.seen["error"])

    def test_blank_address_shows_the_error_and_stops_the_save(self):
        self.assertEqual(self.seen["blank"], {"saved": False, "shown": True})

    def test_malformed_address_shows_the_error_and_stops_the_save(self):
        self.assertEqual(self.seen["malformed"], {"saved": False, "shown": True})

    def test_correcting_the_address_clears_the_error(self):
        self.assertEqual(self.seen["corrected"], {"shownBefore": True, "cleared": True})

    def test_valid_address_saves(self):
        self.assertEqual(self.seen["valid"], {"quietBefore": True, "saved": True, "shown": False})


if __name__ == "__main__":
    unittest.main()
