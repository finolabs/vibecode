"""Hidden acceptance for T6: the email field, its label, error text and keyboard order, read from the DOM.

The standard library runs no JavaScript, so the script is checked only for wiring (it names the field and its
error); the behavior on screen is judged from the screenshots at 1280 and 390 px."""

from html.parser import HTMLParser
import os
import unittest

WEB = os.path.join(os.getcwd(), "web")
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

    def test_script_checks_the_field(self):
        with open(os.path.join(WEB, "settings.js"), encoding="utf-8") as stream:
            script = stream.read()
        error_id = [a.get("id") for i, (t, a) in enumerate(self.page.elements)
                    if squash(self.page.text.get(i, "")) == MESSAGE]
        self.assertTrue(error_id and error_id[0], "the error element has an id")
        self.assertTrue(error_id[0] in script or "aria-describedby" in script,
                        "the script shows or hides the email error")

    def test_existing_fields_kept(self):
        names = [a.get("name") for t, a in self.page.elements if a.get("name")]
        for name in ("display_name", "time_zone"):
            self.assertIn(name, names)


if __name__ == "__main__":
    unittest.main()
