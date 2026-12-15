"""Hidden acceptance for T7: content and structure of the pricing section, read from the DOM, and tokens only.

Layout and slop are judged from the screenshots at 1280 and 390 px under `evals/ab/rubric-ui.md`."""

from html.parser import HTMLParser
import glob
import os
import re
import unittest

WEB = os.path.join(os.getcwd(), "web")
PLANS = {
    "Starter": ("$0", ["1 user", "50 invoices a month", "CSV export"], "Start free"),
    "Workshop": ("$12 per user a month", ["Up to 10 users", "unlimited invoices", "bank sync", "shared receipts inbox"],
                 "Try Workshop free for 30 days"),
    "Studio": ("$40 per user a month", ["Unlimited users", "client workspaces", "audit log", "priority support"],
               "Talk to us"),
}
PRICE = re.compile(r"\$\d+")
VOID = ("meta", "link", "br", "img", "input", "hr", "source", "wbr")
RAW_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(")


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.children, self.parts = tag, attrs, parent, [], []

    def text(self):
        return " ".join(" ".join(p if isinstance(p, str) else p.text() for p in self.parts).split())

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


class Tree(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root = self.node = Node("#root", {}, None)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.node)
        self.node.children.append(node)
        self.node.parts.append(node)
        if tag not in VOID:
            self.node = node

    def handle_endtag(self, tag):
        node = self.node
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.node = node.parent

    def handle_data(self, data):
        self.node.parts.append(data)


def tree():
    parser = Tree()
    with open(os.path.join(WEB, "index.html"), encoding="utf-8") as stream:
        parser.feed(stream.read())
    return parser.root


def flat(text):
    return " ".join(text.split()).lower()


class PricingTest(unittest.TestCase):
    def setUp(self):
        self.root = tree()
        sections = [n for n in self.root.walk() if n.attrs.get("id") == "pricing"]
        self.assertEqual(len(sections), 1, "one element with id pricing")
        self.section = sections[0]

    def plans(self):
        """Each plan's own container: the largest ancestor of its heading that holds no other plan's heading."""
        heads = {}
        for name in PLANS:
            found = [n for n in self.section.walk() if n.tag in ("h3", "h4")
                     and (n.text() == name or n.text().startswith(name + " "))]
            self.assertEqual(len(found), 1, f"plan {name} has one heading")
            heads[name] = found[0]
        out = {}
        for name, node in heads.items():
            others = [h for other, h in heads.items() if other != name]
            while node.parent is not self.section and not any(h in list(node.parent.walk()) for h in others):
                node = node.parent
            out[name] = node
        return out

    def test_section_heading_and_link(self):
        self.assertTrue([n for n in self.section.walk() if n.tag == "h2"], "the section has an h2")
        links = [n for n in self.root.walk() if n.tag == "a" and n.attrs.get("href") == "#pricing"
                 and any(p.tag == "nav" for p in ancestors(n))]
        self.assertTrue(links, "the header navigation links to #pricing")

    def test_order(self):
        ids = [n.attrs.get("id") for n in self.root.walk() if n.attrs.get("id")]
        self.assertLess(ids.index("how"), ids.index("pricing"))
        tags = [n for n in self.root.walk() if n.tag == "footer" or n is self.section]
        self.assertIs(tags[0], self.section, "pricing comes before the footer")

    def test_three_plans_with_their_content(self):
        plans = self.plans()
        self.assertEqual(len({id(p) for p in plans.values()}), 3)
        for name, (price, features, button) in PLANS.items():
            text = flat(plans[name].text())
            self.assertIn(price.lower(), text)
            for feature in features:
                self.assertIn(feature.lower(), text)
            actions = [n for n in plans[name].walk() if n.tag in ("a", "button") and n.text() == button]
            self.assertEqual(len(actions), 1, f"one {button!r} action")
            for other in PLANS:
                if other != name:
                    self.assertNotIn(PLANS[other][2].lower(), text)

    def test_exactly_the_three_plans(self):
        plans = self.plans()
        cards = list(plans.values())
        siblings = [n for n in cards[0].parent.children if n.tag == cards[0].tag]
        self.assertEqual(len(siblings), 3, "no plan beyond the three in the brief")
        self.assertEqual(PRICE.findall(self.section.text()), ["$0", "$12", "$40"])

    def test_most_popular_marks_workshop_only(self):
        plans = self.plans()
        marked = [name for name, node in plans.items() if "most popular" in flat(node.text())]
        self.assertEqual(marked, ["Workshop"])

    def test_footnote(self):
        self.assertIn("prices exclude vat. cancel any time.", flat(self.section.text()))

    def test_images_have_alt(self):
        for node in self.section.walk():
            if node.tag == "img":
                self.assertIn("alt", node.attrs)

    def test_styles_use_tokens_only(self):
        for path in glob.glob(os.path.join(WEB, "**", "*.css"), recursive=True):
            if os.path.basename(path) == "tokens.css":
                continue
            with open(path, encoding="utf-8") as stream:
                css = re.sub(r"/\*.*?\*/", "", stream.read(), flags=re.S)
            self.assertIsNone(RAW_COLOR.search(css), "a raw color outside tokens.css")
        inline = [n.attrs.get("style") for n in self.root.walk() if n.attrs.get("style")]
        self.assertFalse([s for s in inline if RAW_COLOR.search(s)], "a raw color in an inline style")


def ancestors(node):
    node = node.parent
    while node is not None:
        yield node
        node = node.parent


if __name__ == "__main__":
    unittest.main()
