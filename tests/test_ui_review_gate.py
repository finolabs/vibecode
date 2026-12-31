"""The ui-review-gate snippets give known answers on a fixed fixture, read the page only, and the skill stays self-contained.

The snippets run in node against the fake DOM of tests/ui_snippet_runner.js: no browser is launched, and the
fixture's boxes come from its style attributes, so real layout and the CSS cascade are not exercised here.
"""
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from html.parser import HTMLParser
from pathlib import Path

# select-tests: reads skills/ui-review-gate/

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills/ui-review-gate"
SCRIPTS = SKILL / "scripts"
FIXTURE = ROOT / "tests/fixtures/ui-review-gate/page.html"
RUNNER = ROOT / "tests/ui_snippet_runner.js"
NODE = shutil.which("node") or ("/opt/homebrew/bin/node" if Path("/opt/homebrew/bin/node").exists() else None)
VOID = {"input", "meta", "link", "br", "img", "hr"}


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root = None
        self.stack = []

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": {k: (v if v is not None else "") for k, v in attrs}, "children": []}
        if self.stack:
            self.stack[-1]["children"].append(node)
        else:
            self.root = node
        if tag not in VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop()["tag"] == tag:
                break

    def handle_data(self, data):
        if self.stack and data.strip():
            self.stack[-1]["children"].append({"text": data})


def fixture_tree():
    parser = _Tree()
    parser.feed(FIXTURE.read_text(encoding="utf-8"))
    return parser.root


@unittest.skipUnless(NODE, "node is not installed")
class SnippetResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tree = Path(cls.tmp.name) / "tree.json"
        cls.tree.write_text(json.dumps(fixture_tree()), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_snippet(self, name, viewport=390):
        done = subprocess.run([NODE, str(RUNNER), str(SCRIPTS / name), str(self.tree), str(viewport)],
                              capture_output=True, text=True, timeout=30, env={})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_contrast_applies_the_threshold_by_text_size(self):
        out = self.run_snippet("contrast.js")
        by_id = {(r["kind"], r["id"]): r for r in out["results"]}
        grey = by_id[("text", "grey-text")]
        self.assertEqual((grey["ratio"], grey["threshold"], grey["pass"], grey["large"]), (3.89, 4.5, False, False))
        large = by_id[("text", "large-grey")]
        self.assertEqual((large["ratio"], large["threshold"], large["pass"], large["large"]), (3.89, 3, True, True))
        self.assertEqual(by_id[("text", "dark-text")]["ratio"], 21)
        button = by_id[("component", "small")]
        self.assertEqual((button["boundary"], button["threshold"], button["pass"]), ("background", 3, True))
        field = by_id[("component", "email")]
        self.assertIsNone(field["pass"])
        self.assertTrue(field["uncertain"])
        near = by_id[("text", "near-threshold")]
        # 4.4968:1 is a failure; the ratio is compared raw and shown rounded down, never up to 4.5.
        self.assertEqual((near["ratio"], near["pass"]), (4.49, False))
        faded = by_id[("text", "faded-text")]
        self.assertTrue(faded["uncertain"], "opacity on an ancestor above an opaque background is uncertain")
        self.assertEqual(out["failures"], 2)

    def test_targets_block_below_24_px_and_flag_24_to_43_as_low(self):
        out = self.run_snippet("targets.js")
        by_id = {r["id"]: r for r in out["results"]}
        self.assertEqual((by_id["small"]["size"], by_id["small"]["severity"], by_id["small"]["exception"]),
                         ("below-24", "blocking", None))
        self.assertEqual(by_id["small"]["criterion"], "2.5.8")
        self.assertEqual((by_id["medium"]["size"], by_id["medium"]["severity"]), ("24-43", "low"))
        self.assertEqual((by_id["spaced"]["severity"], by_id["spaced"]["exception"]), ("low", "spacing"))
        self.assertEqual((by_id["inline-link"]["severity"], by_id["inline-link"]["exception"]), ("low", "inline"))
        self.assertEqual((by_id["wrapped-link"]["severity"], by_id["wrapped-link"]["exception"]), ("low", "inline"))
        # Text in a sibling block is not the link's sentence: close, undersized links there stay blocking.
        self.assertEqual((by_id["standalone-link"]["severity"], by_id["standalone-link"]["exception"]), ("blocking", None))
        # Text before an intervening block is another line: the links after it stay blocking.
        self.assertEqual((by_id["run-link"]["severity"], by_id["run-link"]["exception"]), ("blocking", None))
        # A block inside the wrapper breaks the run as well.
        self.assertEqual((by_id["nested-link"]["severity"], by_id["nested-link"]["exception"]), ("blocking", None))
        # A block inside a wrapper ends the line for every level above it too.
        self.assertEqual((by_id["deep-link"]["severity"], by_id["deep-link"]["exception"]), ("blocking", None))
        # A forced line break ends the line; a display: contents wrapper is transparent.
        self.assertEqual((by_id["br-link"]["severity"], by_id["br-link"]["exception"]), ("blocking", None))
        self.assertEqual((by_id["contents-link"]["severity"], by_id["contents-link"]["exception"]), ("low", "inline"))
        # A hidden element adds no break between the link and its sentence.
        self.assertEqual((by_id["hidden-link"]["severity"], by_id["hidden-link"]["exception"]), ("low", "inline"))
        # Every inline exception is a heuristic reading, marked for a check by eye.
        self.assertTrue(by_id["inline-link"]["uncertain"] and by_id["wrapped-link"]["uncertain"])
        self.assertNotIn("email", by_id, "a 48 px tall field is not reported")
        self.assertEqual(out["blocking"], 11)

    def test_overflow_names_the_outermost_cause_and_allows_scroll_regions(self):
        out = self.run_snippet("overflow.js")
        self.assertTrue(out["horizontalScroll"])
        self.assertEqual((out["viewport"], out["scrollWidth"]), (390, 600))
        self.assertEqual([c["id"] for c in out["culprits"]], ["wide"])
        self.assertEqual([r["id"] for r in out["scrollRegions"]], ["table-wrap"])

    def test_overflow_is_clear_when_the_viewport_is_wide_enough(self):
        out = self.run_snippet("overflow.js", viewport=1440)
        self.assertFalse(out["horizontalScroll"])
        self.assertEqual(out["culprits"], [])

    def test_fields_lists_the_form_in_order_without_values(self):
        out = self.run_snippet("fields.js")
        self.assertEqual(out["order"], ["email", "full_name", "phone"])
        email, name, phone = out["fields"]
        self.assertEqual((email["type"], email["autocomplete"], email["label"], email["labelSource"], email["required"]),
                         ("email", "email", "Email", "label-for", True))
        self.assertEqual((name["label"], name["labelSource"], name["required"]), ("Full name", "aria-label", False))
        self.assertEqual((phone["type"], phone["inputmode"], phone["labelSource"]), ("tel", "tel", "placeholder-only"))
        self.assertTrue(all(f["form"] == 0 for f in out["fields"]))
        self.assertFalse(any("value" in f for f in out["fields"]))


@unittest.skipUnless(NODE, "node is not installed")
class ClearanceSnippet(unittest.TestCase):
    """clearance.js on its own fixture: a split layout with a divider and a ruled row with fills beside it."""

    def run_clearance(self):
        parser = _Tree()
        parser.feed((ROOT / "tests/fixtures/ui-review-gate/clearance.html").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "tree.json"
            tree.write_text(json.dumps(parser.root), encoding="utf-8")
            done = subprocess.run([NODE, str(RUNNER), str(SCRIPTS / "clearance.js"), str(tree), "1440"],
                                  capture_output=True, text=True, timeout=30, env={})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_fills_closer_than_8_px_to_a_rule_are_reported_with_the_gap(self):
        out = self.run_clearance()
        found = {(f["fill"]["id"], (f.get("rule") or f.get("other"))["id"]): f["gap"] for f in out["findings"]}
        self.assertEqual(found, {("tight-left", "divider"): 4, ("row-touch", "rule-row"): 0, ("band", "nav"): 0,
                                 ("row-selected", "divider-a"): 0, ("row-selected", "divider-b"): 0,
                                 ("row-over", "overlap-rule"): 0})
        self.assertEqual(out["min"], 8)
        self.assertFalse(out["capped"])

    def test_a_rule_that_is_the_fills_own_edge_is_uncertain_not_an_overlap(self):
        marks = {(f["fill"]["id"], f["rule"]["id"]): (f.get("boundary", False), f["uncertain"])
                 for f in self.run_clearance()["findings"] if f["against"] == "rule"}
        # A band under a nav's bottom border, and a selected row between its own row dividers: the fill's boundary.
        for pair in (("band", "nav"), ("row-selected", "divider-a"), ("row-selected", "divider-b")):
            self.assertEqual(marks[pair], (True, True), pair)
        # A highlight shorter than the rule it touches, and a fill that crosses a rule, stay real overlaps.
        self.assertEqual(marks[("row-touch", "rule-row")], (False, False))
        self.assertEqual(marks[("row-over", "overlap-rule")], (False, False))

    def test_fills_that_clear_the_rule_are_not_reported(self):
        ids = {f["fill"]["id"] for f in self.run_clearance()["findings"]}
        self.assertNotIn("clear-right", ids)
        self.assertNotIn("row-inset", ids)


# The grid page: a 1280 by 720 slide, drawn at half size at (100, 50) of a 1440 px viewport. Positions below are
# root pixels; the fake DOM gets their rendered viewport boxes.
OX, OY, HALF = 100, 50, 0.5
SLIDE_PROFILE = {"root": "#slide", "base": 8, "margin": 64, "lineStep": 8, "majors": [64 * i for i in range(1, 20)]}


def at(x, y, w, h):
    return f"left: {OX + x * HALF}px; top: {OY + y * HALF}px; width: {w * HALF}px; height: {h * HALF}px"


def line(x, y, w, h):
    return f"{OX + x * HALF},{OY + y * HALF},{w * HALF},{h * HALF}"


def node(tag, style="", *children, text=None, **attrs):
    kids = list(children) + ([{"text": text}] if text else [])
    return {"tag": tag, "attrs": {**{k.replace("_", "-"): v for k, v in attrs.items()}, "style": style}, "children": kids}


def page(*children, html_class=None, root_style=None, root_id="slide"):
    root = node("div", root_style or f"left: {OX}px; top: {OY}px; width: 640px; height: 360px; transform: scale(0.5)",
                *children, id=root_id)
    html = node("html", "", node("body", "", root))
    if html_class:
        html["attrs"]["class"] = html_class
    return html


FILL = "; background-color: rgb(30, 90, 200)"
SLIDE = page(
    node("div", at(64, 64, 128, 64) + FILL, id="box-on"),
    node("div", at(70, 64, 128, 60) + FILL, id="box-off"),
    node("div", at(64.4, 160, 128, 64) + FILL, id="box-sub"),
    node("div", at(64, 256, 128, 64) + "; padding: 12px; margin: 16px; gap: 8px", id="spaced"),
    node("p", at(256, 64, 256, 40) + "; line-height: 20px", text="Twenty", id="lh-20", data_lines=line(256, 64, 100, 20)),
    node("p", at(256, 128, 256, 48) + "; line-height: 24px", text="On major", id="lh-24", data_lines=line(256, 128, 100, 24)),
    node("p", at(384, 256, 256, 48) + "; line-height: 24px", text="Off major", id="text-off",
         data_lines=line(392, 256, 100, 24)),
    node("div", at(512, 64, 256, 64) + "; text-align: center; line-height: 24px", text="Centred", id="c-on",
         data_lines=line(600, 84, 80, 24)),
    node("div", at(516, 160, 256, 64) + "; text-align: center; line-height: 24px", text="Centred", id="c-off",
         data_lines=line(604, 180, 80, 24)),
    node("div", at(778, 64, 128, 48), node("span", at(810, 76, 64, 24) + "; line-height: 24px", text="Go", id="lc-off-text"),
         id="lc-off"),
    node("div", at(776, 160, 128, 48), node("span", at(808, 172, 64, 24) + "; line-height: 24px", text="Go", id="lc-on-text"),
         id="lc-on"),
    node("p", at(896, 64, 256, 48) + "; text-align: right; line-height: 24px", text="Right", id="right",
         data_lines=line(1000, 64, 152, 24)),
    node("span", at(64, 384, 24, 24), node("svg", at(64, 384, 24, 24)), id="icon-on"),
    node("svg", at(66, 424, 20, 20), id="icon-off"),
    node("svg", at(640, 320, 512, 256),
         node("rect", at(648, 328, 496, 240), **{"class": "panel"}),
         node("text", at(650, 336, 40, 16), text="Label", id="label"),
         node("line", at(700, 560, 1, 8), id="tick", **{"class": "tick"}),
         node("circle", at(703, 400, 8, 8), id="dot", **{"class": "data"}), id="chart"),
    node("div", at(70, 70, 20, 20) + "; display: none" + FILL, id="hidden"),
)


def box(x, y, w, h):
    return f"left: {x}px; top: {y}px; width: {w}px; height: {h}px"


def web_page(width):
    """A clean product page on an 8 px base at one viewport width, with what real layouts do: a full-bleed hero,
    a centred wrapper with auto margins, fluid card widths, 1 px borders on the cards, a text-sized button with
    an icon centred in it and a ruled table. Two elements break the base on purpose, and one marked region opts out."""
    wl = (width - 1200) / 2
    centred = f"; margin-left: {wl}px; margin-right: {wl}px"
    border = "; border-top-width: 1px; border-right-width: 1px; border-bottom-width: 1px; border-left-width: 1px; " \
        "border-top-style: solid; border-right-style: solid; border-bottom-style: solid; border-left-style: solid"
    card_w = (1200 - 2 * 16) / 3
    cards = [node("article", box(wl + i * (card_w + 16), 608, card_w, 242) + border + "; padding-top: 24px; padding-right: 24px; "
                  "padding-bottom: 24px; padding-left: 24px; background-color: rgb(255, 255, 255)",
                  node("h3", box(wl + i * (card_w + 16) + 25, 633, card_w - 50, 28) + "; line-height: 28px; margin-bottom: 8px",
                       text=f"Store {i + 1}", data_lines=f"{wl + i * (card_w + 16) + 25},633,72.5,28"),
                  node("p", box(wl + i * (card_w + 16) + 25, 669, card_w - 50, 48) + "; line-height: 24px",
                       text="Stock cover and sell-through for the week.",
                       data_lines=f"{wl + i * (card_w + 16) + 25},669,300.2,24;{wl + i * (card_w + 16) + 25},693,120.6,24"),
                  id=f"card-{i}") for i in range(3)]
    rows = [node("tr", box(wl, 944 + 48 * i, 1200, 48) + "; border-bottom-width: 1px; border-bottom-style: solid; "
                 "border-bottom-color: rgb(220, 220, 220)" + ("; background-color: rgb(240, 244, 255)" if i == 1 else ""),
                 node("td", box(wl, 944 + 48 * i, 300, 47) + "; padding-top: 8px; padding-bottom: 8px; padding-left: 16px; "
                      "padding-right: 16px; line-height: 24px", text=f"Row {i}", data_lines=f"{wl + 16},{952 + 48 * i},44.1,24"),
                 id=f"row-{i}") for i in range(3)]
    root = node("div", box(0, 0, width, 1300),
                node("header", box(0, 0, width, 64) + "; padding-top: 16px; padding-left: 24px; border-bottom-width: 1px; "
                     "border-bottom-style: solid; border-bottom-color: rgb(220, 220, 220); background-color: rgb(255, 255, 255)",
                     node("div", box(24, 16, 73.6, 32) + "; line-height: 32px", text="Brand", data_lines="24,16,73.6,32"),
                     id="header"),
                node("section", box(0, 64, width, 480) + "; padding-top: 80px; background-color: rgb(240, 244, 255)",
                     node("div", box(wl, 144, 1200, 320) + centred,
                          node("h1", box(wl, 144, 1200, 112) + "; line-height: 56px; margin-bottom: 24px",
                               text="Plan stock with less guesswork", data_lines=f"{wl},144,760.4,56;{wl},200,512.9,56"),
                          node("a", box(wl, 280, 161.37, 40) + "; display: inline-flex; padding-top: 8px; padding-bottom: 8px; "
                               "padding-left: 24px; padding-right: 24px; column-gap: 8px; background-color: rgb(30, 90, 200)",
                               node("svg", box(wl + 24, 288, 24, 24)),
                               node("span", box(wl + 56, 288, 81.37, 24) + "; line-height: 24px", text="Get started",
                                    data_lines=f"{wl + 56},288,81.37,24"), id="cta"),
                          id="hero-wrap"), id="hero"),
                node("section", box(0, 544, width, 370) + "; padding-top: 64px; padding-bottom: 64px",
                     node("div", box(wl, 608, 1200, 242) + centred + "; display: grid; column-gap: 16px", *cards, id="cards"),
                     id="card-section"),
                node("table", box(wl, 944, 1200, 144) + centred, *rows, id="table"),
                node("div", box(wl, 1120, 400, 60) + centred,
                     node("div", box(wl + 6, 1120, 100, 20) + "; background-color: rgb(30, 90, 200)", id="nudged"),
                     node("div", box(wl, 1150, 200, 20) + "; padding-left: 13px", id="odd-padding"), id="holder"),
                node("div", box(wl, 1200, 400, 60) + "; padding-left: 13px", node("div", box(wl + 13, 1200, 100, 21)
                     + "; padding-top: 5px; background-color: rgb(30, 90, 200)", id="widget-inner"),
                     id="widget", data_fnl_grid="off"),
                id="page")
    return node("html", "", node("body", "", root))


WEB_PROFILE = {"root": "#page", "base": 8, "lineStep": 4, "majors": None}


@unittest.skipUnless(NODE, "node is not installed")
class GridSnippets(unittest.TestCase):
    """grid.js and grid-overlay.js on fake pages: the grid profile, the off-grid checks and the overlay toggle."""

    def run_on(self, snippet, tree, profile=None, viewport=1440, runs=1):
        with tempfile.TemporaryDirectory() as tmp:
            tree_path, profile_path = Path(tmp) / "tree.json", Path(tmp) / "profile.json"
            tree_path.write_text(json.dumps(tree), encoding="utf-8")
            if profile is not None:
                profile_path.write_text(json.dumps(profile), encoding="utf-8")
            done = subprocess.run([NODE, str(RUNNER), str(SCRIPTS / snippet), str(tree_path), str(viewport),
                                   str(profile_path) if profile is not None else "-", str(runs)],
                                  capture_output=True, text=True, timeout=30, env={})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def by_id(self, out):
        found = {}
        for r in out["results"]:
            if "element" in r:
                found.setdefault(r["element"]["id"], []).append(r)
        return found

    def test_slide_reports_off_grid_boxes_spacing_text_icons_and_charts(self):
        out = self.run_on("grid.js", SLIDE, SLIDE_PROFILE)
        self.assertTrue(out["ok"])
        self.assertEqual((out["root"]["left"], out["root"]["scale"]), (100, 0.5))
        found = self.by_id(out)
        rules = {k: [(r["rule"], r["severity"]) for r in v] for k, v in found.items()}
        self.assertEqual(rules, {
            "box-off": [("grid-box", "medium")], "box-sub": [("grid-box", "low")],
            "spaced": [("grid-spacing", "medium")], "text-off": [("grid-text-edge", "medium")],
            "c-off": [("grid-box", "medium")], "lc-off": [("grid-box", "medium")],
            "icon-off": [("grid-icon", "medium")], "label": [("grid-chart", "medium")],
            "tick": [("grid-chart", "medium")]})
        self.assertEqual(set(found["box-off"][0]["off"]), {"left", "height"})
        self.assertEqual((found["box-off"][0]["off"]["left"]["nearest"], found["box-off"][0]["off"]["height"]["nearest"]),
                         (72, 64))
        self.assertTrue(found["box-sub"][0]["off"]["left"]["subpixel"])
        self.assertEqual(set(found["spaced"][0]["off"]), {"paddingTop", "paddingRight", "paddingBottom", "paddingLeft"})
        edge = found["text-off"][0]["off"]["textLeft"]
        self.assertEqual((edge["at"], edge["nearest"], edge["off"]), (392, 384, 8))
        self.assertIn("css-aligned", found["c-off"][0]["why"])
        self.assertIn("layout-centred", found["lc-off"][0]["why"])
        self.assertEqual(found["tick"][0]["major"], {"nearest": 704, "off": 4})
        heights = [r for r in out["results"] if r["rule"] == "grid-line-height"]
        self.assertEqual([(r["value"], r["nearest"], r["count"]) for r in heights], [("20px", 24, 1)])

    def test_slide_returns_the_painted_boxes_and_text_edges_for_the_pixel_cross_check(self):
        out = self.run_on("grid.js", SLIDE, SLIDE_PROFILE)
        boxes = {b["id"]: b for b in out["edges"]["boxes"]}
        self.assertEqual(set(boxes), {"box-on", "box-off", "box-sub"})
        self.assertEqual((boxes["box-on"]["left"], boxes["box-on"]["right"], boxes["box-on"]["bottom"]), (64, 192, 128))
        self.assertEqual({t["id"]: t["left"] for t in out["edges"]["text"]}, {"lh-20": 256, "lh-24": 256, "text-off": 392})
        ink = {(a["left"], a["top"]) for a in out["edges"]["ink"]}
        self.assertTrue({(256, 64), (600, 84), (810, 76)} <= ink, "every text area, exempt text included, masks glyph edges")
        self.assertEqual((out["profile"]["source"], len(out["profile"]["majors"])), ("global", 19))

    def test_web_on_a_4_px_base_without_majors_skips_text_edges_and_keeps_the_line_step(self):
        web = page(node("p", at(130, 0, 300, 56) + "; line-height: 28px", text="Body", id="body-28",
                        data_lines=line(130, 0, 300, 28)),
                   node("p", at(128, 64, 300, 40) + "; line-height: 20px", text="Small", id="small-20"),
                   node("p", at(128, 128, 300, 44) + "; line-height: 22px", text="Odd", id="odd-22"),
                   node("svg", at(640, 320, 512, 256), node("line", at(700, 560, 1, 8), **{"class": "tick"}), id="chart"))
        out = self.run_on("grid.js", web, {"root": "#slide", "base": 4, "majors": None, "lineStep": 4})
        self.assertIsNone(out["profile"]["majors"])
        self.assertEqual([r["rule"] for r in out["results"]], ["grid-line-height"])
        self.assertEqual(out["results"][0]["value"], "22px")
        overlay = self.run_on("grid-overlay.js", web, {"root": "#slide", "base": 4, "majors": None})
        self.assertEqual((overlay["on"], overlay["majors"], overlay["base"]), (True, 0, 4))

    def test_line_step_follows_the_profile_not_the_spacing_base(self):
        web = page(node("p", at(0, 0, 300, 40) + "; line-height: 20px", text="Web", id="web-20"))
        self.assertEqual(self.run_on("grid.js", web, {"root": "#slide", "base": 8, "lineStep": 4})["results"], [])
        fixed = self.run_on("grid.js", web, {"root": "#slide", "base": 8, "lineStep": 8})
        self.assertEqual([r["value"] for r in fixed["results"]], ["20px"])

    def test_declared_grid_columns_resolve_to_column_starts_at_each_width(self):
        style = "left: 0px; top: 0px; width: {w}px; height: 400px; display: grid; padding-left: 16px; " \
                "padding-right: 16px; grid-template-columns: {cols}; column-gap: {gap}px"
        wide = page(root_style=style.format(w=752, cols="160px 160px 160px 160px", gap=16), root_id="layout")
        narrow = page(root_style=style.format(w=384, cols="168px 168px", gap=16), root_id="layout")
        profile = {"root": "#layout", "base": 8, "majors": "columns"}
        self.assertEqual(self.run_on("grid.js", wide, profile)["profile"]["majors"], [16, 192, 368, 544])
        self.assertEqual(self.run_on("grid.js", narrow, profile)["profile"]["majors"], [16, 200])
        centred = page(root_style=style.format(w=800, cols="160px 160px 160px 160px", gap=16)
                       + "; justify-content: center", root_id="layout")
        self.assertEqual(self.run_on("grid.js", centred, profile)["profile"]["majors"], [56, 232, 408, 584])

    def test_without_a_profile_the_defaults_apply_and_no_major_is_assumed(self):
        out = self.run_on("grid.js", SLIDE)
        self.assertEqual((out["profile"]["source"], out["profile"]["base"], out["profile"]["majors"]), ("default", 8, None))
        self.assertFalse([r for r in out["results"] if r["rule"] == "grid-text-edge"])

    def test_a_clean_web_page_gives_no_medium_finding_at_two_widths(self):
        for width in (1366, 1440):
            with self.subTest(width=width):
                out = self.run_on("grid.js", web_page(width), WEB_PROFILE, viewport=width)
                self.assertTrue(out["ok"])
                medium = sorted((r["element"]["id"], r["rule"]) for r in out["results"]
                                if r["severity"] == "medium" and "element" in r)
                # Only the two planted breaks: a first child nudged 6 px in, and 13 px of padding.
                self.assertEqual(medium, [("nudged", "grid-box"), ("odd-padding", "grid-spacing")])
                self.assertEqual(set(self.by_id(out)["nudged"][0]["off"]), {"offsetLeft"})
                self.assertFalse([r for r in out["results"] if r.get("rule") == "grid-line-height"])
                self.assertNotIn("widget-inner", self.by_id(out))
                self.assertNotIn("widget", self.by_id(out))

    def test_the_printed_framework_profile_drives_grid_js(self):
        with tempfile.TemporaryDirectory() as repo:
            Path(repo, "app.css").write_text('@import "tailwindcss";\n', encoding="utf-8")
            done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / "grid_profile.py"), "--repo", repo,
                                   "--width", "1440"], capture_output=True, text=True, timeout=60, env={})
        profile = json.loads(done.stdout)["profile"]
        self.assertEqual(profile["framework"], "tailwind")
        # Tailwind's .container is not centred by default: no finding. Bootstrap's would be.
        tree = page(node("div", "left: 0px; top: 0px; width: 1280px; height: 100px", id="wrap", **{"class": "container"}),
                    root_style="left: 0px; top: 0px; width: 1440px; height: 400px")
        out = self.run_on("grid.js", tree, profile)
        self.assertEqual([r for r in out["results"] if r["rule"] == "grid-container"], [])
        out = self.run_on("grid.js", tree, {**profile, "framework": "bootstrap"})
        self.assertEqual([r["element"]["id"] for r in out["results"] if r["rule"] == "grid-container"], ["wrap"])

    def test_a_missing_root_is_reported_not_guessed(self):
        out = self.run_on("grid.js", SLIDE, {**SLIDE_PROFILE, "root": "#nowhere"})
        self.assertEqual((out["ok"], out["reason"]), (False, "no element matches the grid root"))
        overlay = self.run_on("grid-overlay.js", SLIDE, {**SLIDE_PROFILE, "root": "#nowhere"})
        self.assertEqual((overlay["on"], overlay["reason"]), (False, "no element matches the grid root"))

    def test_overlay_adds_one_marked_element_and_the_second_run_removes_it(self):
        out = self.run_on("grid-overlay.js", SLIDE, SLIDE_PROFILE, runs=2)
        first, second = out["runs"]
        self.assertEqual((first["on"], first["majors"], first["scale"], first["productOverlay"]), (True, 19, 0.5, None))
        self.assertEqual((second["on"], second["removed"]), (False, True))
        drawn = out["dom"][0]
        added = [c for c in drawn["children"] if c["tag"] == "div"]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["attrs"]["data-fnl-grid"], "on")
        self.assertIn("pointer-events:none", added[0]["attrs"]["style"])
        self.assertIn("left:100px;top:50px;width:640px;height:360px", added[0]["attrs"]["style"])
        self.assertEqual({**drawn, "children": [c for c in drawn["children"] if c is not added[0]]}, SLIDE)
        self.assertEqual(out["dom"][1], SLIDE, "the second run leaves the page as it was")

    def test_a_product_overlay_is_reported_and_not_used(self):
        out = self.run_on("grid-overlay.js", page(html_class="g8"), SLIDE_PROFILE, runs=1)
        self.assertTrue(out["on"])
        self.assertIn("not used", out["productOverlay"])

    def test_grid_ignores_its_own_overlay(self):
        out = self.run_on("grid-overlay.js", SLIDE, SLIDE_PROFILE, runs=1)
        self.assertTrue(out["on"])
        # The overlay sits outside the root; measuring the whole document with it drawn changes nothing either.
        with_overlay = page(*SLIDE["children"][0]["children"][0]["children"])
        with_overlay["children"].append(node("div", "left: 100px; top: 50px; width: 640px; height: 360px; "
                                             "background-color: rgb(255, 0, 0)", data_fnl_grid="on"))
        plain = self.run_on("grid.js", SLIDE)
        drawn = self.run_on("grid.js", with_overlay)
        self.assertEqual(plain["results"], drawn["results"])

    def test_a_framework_profile_softens_spacing_on_its_scale_and_checks_its_container(self):
        web = node("html", "", node("body", "",
            node("div", "left: 0px; top: 0px; width: 400px; height: 40px; padding: 12px", id="on-scale"),
            node("div", "left: 0px; top: 80px; width: 400px; height: 40px; padding: 10px", id="off-scale"),
            node("div", "left: 70px; top: 160px; width: 1140px; height: 40px", id="fits", **{"class": "container"}),
            node("div", "left: 0px; top: 240px; width: 1200px; height: 40px", id="wide", **{"class": "container"})))
        profile = {"base": 8, "frameworkBase": 4, "scale": [4, 8, 16, 24, 48], "container": 1140,
                   "framework": "bootstrap"}
        found = self.by_id(self.run_on("grid.js", web, profile, viewport=1280))
        self.assertEqual([(r["rule"], r["severity"]) for r in found["on-scale"]], [("grid-spacing", "low")])
        self.assertTrue(found["on-scale"][0]["off"]["paddingTop"]["onScale"])
        self.assertEqual([(r["rule"], r["severity"]) for r in found["off-scale"]], [("grid-spacing", "medium")])
        self.assertNotIn("fits", found)
        wide = found["wide"][0]
        self.assertEqual((wide["rule"], wide["width"], wide["expected"], wide["centred"]), ("grid-container", 1200, 1140, False))
        plain = self.by_id(self.run_on("grid.js", web, {"base": 8}, viewport=1280))
        self.assertEqual(plain["on-scale"][0]["severity"], "medium", "without a framework profile 12 px is off the 8 px step")
        self.assertNotIn("wide", plain)



class GridOverlayRules(unittest.TestCase):
    """The overlay is the one snippet that changes the DOM, and only through its own marked element (Q3)."""

    def test_overlay_changes_only_its_own_element(self):
        code = re.sub(r"/\*.*?\*/", "", (SCRIPTS / "grid-overlay.js").read_text(encoding="utf-8"), flags=re.S).strip()
        self.assertTrue(code.startswith("(() => {") and code.endswith("})()"), "one expression")
        forbidden = re.compile(r"\bfetch\b|XMLHttpRequest|WebSocket|sendBeacon|EventSource|\bimport\s*\(|localStorage|"
                               r"sessionStorage|indexedDB|document\.cookie|\blocation\b|\bhistory\b|window\.open|"
                               r"\.submit\(|\.click\(|\.focus\(|removeAttribute|insertBefore|innerHTML|outerHTML|"
                               r"\.value\b|\.style\.|classList")
        self.assertIsNone(forbidden.search(code), forbidden.search(code))
        self.assertEqual(re.findall(r"\.appendChild\((\w+)\)", code), ["el"])
        self.assertEqual(re.findall(r"(\w+)\.remove\(\)", code), ["old"])
        self.assertEqual(set(re.findall(r"el\.setAttribute\(([^,]+),", code)), {"MARK", '"aria-hidden"', '"style"'})
        self.assertEqual(len(re.findall(r"\.setAttribute\(", code)), 3)
        self.assertIn('const MARK = "data-fnl-grid"', code)


INK = "; background-color: rgb(30, 90, 200)"
BADGE = "; background-color: rgb(210, 240, 220); border-radius: 10px"
EDGE = "".join(f"; border-{side}-width: 1px; border-{side}-style: solid" for side in ("top", "right", "bottom", "left"))


def busy_row(i):
    y = 200 + 40 * i
    return node("tr", box(0, y, 1000, 40),
                node("td", box(0, y, 300, 40), node("svg", box(4, y + 8, 16, 16)), text=f"Store {i}"),
                node("td", box(400, y, 200, 40), node("span", box(400, y + 8, 80, 20) + BADGE, text="Running")),
                node("td", box(700, y, 200, 40),
                     node("button", box(700, y + 4, 80, 32) + INK, node("svg", box(704, y + 8, 16, 16)), text="Sync now")))


def calm_row(i):
    y = 200 + 40 * i
    mark = [node("td", box(400, y, 200, 40), node("span", box(400, y + 8, 80, 20) + BADGE, text="Paused", id="paused"))]
    return node("tr", box(0, y, 1000, 40), node("td", box(0, y, 300, 40), text=f"Store {i}"), *(mark if i == 2 else []))


def density_page(busy):
    """The same three stores: busy marks every row and repeats its action, calm marks the one exception."""
    header = node("tr", box(0, 160, 1000, 40), node("th", box(0, 160, 300, 40), text="Name"))
    above = [
        node("section", box(0, 20, 300, 100) + EDGE, node("h2", box(10, 30, 200, 24), text="3 stores running"), id="tile"),
        node("section", box(320, 20, 300, 100) + INK, node("p", box(330, 30, 200, 24), text="3 stores running"), id="tile-b"),
        node("button", box(0, 40, 80, 32) + "; display: none" + INK, text="Sync now", id="gone"),
        node("div", box(0, 40, 80, 32) + "; opacity: 0", node("button", box(0, 40, 80, 32), text="Sync now")),
        node("div", box(700, 20, 100, 40) + "; overflow: hidden",
             node("button", box(900, 20, 80, 32), text="Sync now", id="clipped"),
             node("p", box(700, 20, 200, 20), text="half of these six words shows")),
        node("div", box(0, 40, 1, 1) + "; overflow: hidden", node("span", box(0, 40, 90, 20), text="Screen reader words")),
        node("button", box(0, 900, 80, 32) + INK, text="Sync now", id="below"),
        node("span", box(0, 950, 80, 20) + BADGE, text="Running", id="below-badge"),
    ] if busy else [node("button", box(0, 40, 80, 32) + INK, text="Add store", id="main")]
    rows = [(busy_row if busy else calm_row)(i) for i in range(3)]
    return node("html", "", node("body", "", *above, node("table", box(0, 160, 1000, 160), header, *rows, id="stores")))


@unittest.skipUnless(NODE, "node is not installed")
class DensitySnippet(unittest.TestCase):
    """density.js counts what the viewport shows of a busy and a calm page, and judges neither."""

    def run_density(self, busy):
        return self.run_tree(density_page(busy))

    def run_body(self, *children):
        return self.run_tree(node("html", "", node("body", "", *children)))

    def run_tree(self, page_tree):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "tree.json"
            tree.write_text(json.dumps(page_tree), encoding="utf-8")
            done = subprocess.run([NODE, str(RUNNER), str(SCRIPTS / "density.js"), str(tree), "1440"],
                                  capture_output=True, text=True, timeout=30, env={})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_busy_page_is_counted_without_its_hidden_clipped_and_off_screen_parts(self):
        out = self.run_density(True)
        self.assertEqual((out["controls"]["count"], out["filledControls"]["count"]), (3, 3))
        self.assertEqual(out["sharedNames"]["samples"], [{"name": "sync now", "count": 3}])
        self.assertEqual((out["pills"]["count"], out["pills"]["uncertain"]), (3, True))
        self.assertEqual([(r["id"], r["rows"], r["rowsWithPill"]) for r in out["lists"]["samples"]], [("stores", 3, 3)])
        self.assertEqual((out["icons"]["inControl"]["count"], out["icons"]["outside"]["count"]), (3, 3))
        self.assertEqual({r["text"]: r["count"] for r in out["repeatedTexts"]["samples"]},
                         {"3 stores running": 2, "running": 3, "sync now": 3})
        self.assertEqual({r["id"] for r in out["boxes"]["samples"]}, {"tile", "tile-b"})
        # "Name"; "Store n", "Running" and "Sync now" three times; two tiles of three words; half of a clipped line of six.
        self.assertEqual(out["words"]["count"], 1 + 3 * 5 + 2 * 3 + 3)

    def test_a_calm_page_shows_its_one_exception(self):
        out = self.run_density(False)
        self.assertEqual((out["controls"]["count"], out["sharedNames"]["count"], out["repeatedTexts"]["count"]), (1, 0, 0))
        self.assertEqual([r["id"] for r in out["pills"]["samples"]], ["paused"])
        self.assertEqual([(r["rows"], r["rowsWithPill"]) for r in out["lists"]["samples"]], [(3, 1)])
        self.assertEqual((out["icons"]["outside"]["count"], out["boxes"]["count"]), (0, 0))

    def test_the_output_has_samples_and_no_verdict(self):
        out = self.run_density(True)
        self.assertEqual(set(out["controls"]["samples"][0]), {"tag", "id", "text"})
        self.assertNotRegex(json.dumps(out), r'"(pass|fail|blocking|severity|threshold|limit|score)"')

    def test_a_hidden_prefilled_field_never_reaches_the_output(self):
        out = self.run_body(node("section", box(0, 0, 400, 200) + EDGE, node("p", box(10, 10, 200, 20), text="Notes"),
                                 node("textarea", box(10, 40, 200, 60) + "; display: none", text="private draft"),
                                 node("textarea", box(10, 110, 200, 60), text="open draft"), id="panel"))
        self.assertEqual([(r["id"], r["text"]) for r in out["boxes"]["samples"]], [("panel", "Notes")])
        self.assertNotIn("draft", json.dumps(out))

    def test_a_hidden_label_does_not_change_a_shared_name(self):
        hidden = node("span", box(100, 0, 80, 32) + "; visibility: hidden", text="store 7")
        out = self.run_body(node("button", box(0, 0, 80, 32), text="Open"),
                            node("button", box(100, 0, 80, 32), hidden, text="Open"))
        self.assertEqual(out["sharedNames"]["samples"], [{"name": "open", "count": 2}])

    def test_partly_clipped_text_is_not_a_repeat_or_a_sample(self):
        out = self.run_body(*[node("section", box(x, 0, 100, 40) + EDGE + "; overflow: hidden",
                                   node("b", box(x, 0, 50, 20), text=f"Card {x}"),
                                   node("p", box(x, 20, 200, 20), text="cut away here now")) for x in (0, 200)])
        self.assertEqual((out["repeatedTexts"]["count"], out["words"]["count"]), (0, 2 * 2 + 2 * 2))
        self.assertEqual([r["text"] for r in out["boxes"]["samples"]], ["Card 0", "Card 200"])

    def test_a_fixed_control_is_clipped_by_the_ancestor_that_contains_it(self):
        for style, count in (("", 1), ("; transform: scale(1)", 0), ("; filter: blur(1px)", 0), ("; contain: layout", 0)):
            with self.subTest(style=style):
                out = self.run_body(node("div", box(0, 0, 200, 100) + "; overflow: hidden" + style,
                                         node("button", box(400, 0, 80, 32) + "; position: fixed", text="Send")))
                self.assertEqual((out["controls"]["count"], out["words"]["count"]), (count, count))

    def test_text_in_a_boxless_wrapper_is_counted(self):
        out = self.run_body(node("section", box(0, 0, 300, 100) + EDGE,
                                 node("div", "display: contents; overflow: hidden", text="Three stores open",
                                      data_lines="10,10,120,20"), id="card"))
        self.assertEqual((out["words"]["count"], out["boxes"]["samples"][0]["text"]), (3, "Three stores open"))

    def test_text_the_browser_does_not_paint_is_left_out(self):
        shut = node("details", box(0, 0, 400, 100), node("summary", box(0, 0, 200, 20), text="Shown heading"),
                    node("p", box(0, 30, 200, 20), text="Folded paragraph"), text="Folded loose words")
        skipped = node("div", box(0, 120, 400, 40) + "; content-visibility: hidden", text="Skipped box words")
        opened = node("details", box(0, 200, 400, 60), node("p", box(0, 230, 200, 20), text="Unfolded paragraph"),
                      open="")
        out = self.run_body(shut, skipped, opened)
        dumped = json.dumps(out)
        self.assertNotIn("Folded", dumped)
        self.assertNotIn("Skipped", dumped)
        self.assertEqual(out["words"]["count"], 4)
        self.assertIn("Shown heading", dumped)

    def test_a_pill_marks_only_its_nearest_row(self):
        for outer, row, cell in (("ul", "li", "div"), ("table", "tr", "td")):
            with self.subTest(outer=outer):
                pill = node("span", box(20, 24, 80, 20) + BADGE, text="Paused")
                inner = node("ul", box(20, 20, 300, 40), node("li", box(20, 20, 300, 40), pill), id="inner")
                out = self.run_body(node(outer, box(0, 0, 400, 100), node(row, box(0, 0, 400, 100),
                                                                          node(cell, box(0, 0, 400, 100), inner)), id="outer"))
                self.assertEqual({r["id"]: r["rowsWithPill"] for r in out["lists"]["samples"]}, {"inner": 1, "outer": 0})

    def test_a_long_list_is_counted_inside_the_time_limit(self):
        rows = [node("li", box(0, 0, 400, 40), *[node("span", box(90 * k, 8, 80, 20) + BADGE, text="Paused")
                                                 for k in range(4)]) for _ in range(10000)]
        out = self.run_body(node("ul", box(0, 0, 400, 800), *rows))
        self.assertEqual([(r["rows"], r["rowsWithPill"]) for r in out["lists"]["samples"]], [(10000, 10000)])


class SnippetRules(unittest.TestCase):
    SNIPPETS = ("contrast.js", "targets.js", "overflow.js", "fields.js", "clearance.js", "grid.js", "density.js")
    # Page reads only: nothing that reaches the network, writes storage, navigates, changes the DOM or reads a value.
    FORBIDDEN = re.compile(r"\bfetch\b|XMLHttpRequest|WebSocket|sendBeacon|EventSource|\bimport\s*\(|localStorage|"
                           r"sessionStorage|indexedDB|document\.cookie|\blocation\b|\bhistory\b|window\.open|"
                           r"\.submit\(|\.click\(|\.focus\(|setAttribute|removeAttribute|appendChild|insertBefore|"
                           r"\.remove\(|innerHTML|outerHTML|\.value\b|\.style\.|classList")

    def test_snippets_are_one_read_only_expression(self):
        for name in self.SNIPPETS:
            text = (SCRIPTS / name).read_text(encoding="utf-8")
            code = re.sub(r"/\*.*?\*/", "", text, flags=re.S).strip()
            with self.subTest(snippet=name):
                self.assertTrue(code.startswith("(() => {") and code.endswith("})()"), "one expression")
                self.assertNotRegex(code, r"(?m)//")
                self.assertIsNone(self.FORBIDDEN.search(code), self.FORBIDDEN.search(code))

    def test_skill_states_the_settled_decisions(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for needed in ("Report only", "BLOCKED", "pinned dev dependency", "axe pass skipped",
                       "below 24 by 24 CSS px", "24 to 43 px", "advisory", "no longer an opt-in"):
            self.assertIn(needed, text)
        a11y = (SKILL / "references/accessibility.md").read_text(encoding="utf-8")
        for criterion in ("1.4.3", "1.4.10", "1.4.11", "2.4.11", "2.5.7", "2.5.8", "3.3.7", "3.3.8"):
            self.assertIn(f"| {criterion} ", a11y)
        self.assertIn("2.3.3", a11y)

    def test_skill_folder_is_self_contained(self):
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / SKILL.name
            shutil.copytree(SKILL, installed)
            documents = [installed / "SKILL.md", *(installed / "references").rglob("*.md")]
            # These names refer to the workspace under review or to named companion skills.
            external = {"components.json", "package.json", "post_review.py", "merge_check.py",
                        "review_route.py", "route_pick.py"}
            for path in documents:
                with self.subTest(file=str(path.relative_to(installed))):
                    text = path.read_text(encoding="utf-8")
                    self.assertNotIn("../", text)
                    links = re.findall(r"\]\(([^)#]+)", text)
                    named = set(re.findall(r"(?<![\w./-])((?:(?:scripts|references)/)?[\w.-]+\.(?:md|js|json|py|txt))\b",
                                           text)) - external
                    targets = [path.parent / link for link in links if not link.startswith("https://")]
                    for name in named:
                        if "/" in name:
                            targets.append(installed / name)
                        elif name == "SKILL.md":
                            targets.append(installed / name)
                        else:
                            targets.append(installed / ("references" if name.endswith(".md") else "scripts") / name)
                    for target in targets:
                        self.assertTrue(target.resolve().is_relative_to(installed.resolve()), target)
                        self.assertTrue(target.is_file(), target)
            for script in (installed / "scripts").iterdir():
                with self.subTest(script=script.name):
                    self.assertNotIn("../", script.read_text(encoding="utf-8"))
                    if script.suffix == ".py":
                        command = [sys.executable, "-I", str(script), "--help"]
                    elif NODE and script.suffix == ".js":
                        command = [NODE, "--check", str(script)]
                    else:
                        continue
                    done = subprocess.run(command, cwd=installed, env={}, capture_output=True, text=True, timeout=10)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    if script.suffix == ".py":
                        self.assertIn("usage:", done.stdout)


def _load_pixels():
    spec = importlib.util.spec_from_file_location("grid_pixels", SCRIPTS / "grid_pixels.py")
    module = importlib.util.module_from_spec(spec)
    saved, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = saved
    return module


def encode_png(width, height, pixel, colour=2, row_filter=0, interlace=0, depth=8, extra=b""):
    """A PNG built here from pixel(x, y) -> (r, g, b, a), with one row filter for every row."""
    palette = []
    rows = []
    for y in range(height):
        line = bytearray()
        for x in range(width):
            r, g, b, a = pixel(x, y)
            if colour == 0:
                line += bytes([r])
            elif colour == 2:
                line += bytes([r, g, b])
            elif colour == 3:
                if (r, g, b, a) not in palette:
                    palette.append((r, g, b, a))
                line += bytes([palette.index((r, g, b, a))])
            elif colour == 4:
                line += bytes([r, a])
            else:
                line += bytes([r, g, b, a])
        rows.append(line)
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    raw, prev = bytearray(), bytearray(len(rows[0]))
    for line in rows:
        out = bytearray()
        for i, v in enumerate(line):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if row_filter == 0:
                out.append(v)
            elif row_filter == 1:
                out.append((v - a) & 255)
            elif row_filter == 2:
                out.append((v - b) & 255)
            elif row_filter == 3:
                out.append((v - ((a + b) >> 1)) & 255)
            else:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                out.append((v - (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255)
        raw += bytes([row_filter]) + out
        prev = line

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlace))
    if colour == 3:
        data += chunk(b"PLTE", b"".join(bytes(p[:3]) for p in palette)) + chunk(b"tRNS", bytes(p[3] for p in palette))
    return data + chunk(b"IDAT", zlib.compress(bytes(raw) + extra)) + chunk(b"IEND", b"")


WHITE = (255, 255, 255, 255)


def canvas(x, y):
    """A 320 by 320 root-pixel page: an on-grid box, an off-grid box, a 1 px rule and two text blocks."""
    if 64 <= x < 192 and 40 <= y < 120:
        return (30, 90, 200, 255)
    if 101 <= x < 157 and 160 <= y < 220:
        return (200, 60, 60, 255)
    if 300 <= y < 301:
        return (0, 0, 0, 255)
    for left, top in ((130, 236), (200, 236)):
        for i in range(4):
            ty = top + i * 14
            if ty <= y < ty + 8 and left <= x < left + 40 - i * 5 and int(x) % 5 != 4:
                return (20, 20, 20, 255)
    return WHITE


class GridPixels(unittest.TestCase):
    """grid_pixels.py on PNGs generated here: decoding, bounds, the edges it finds and the cross-check with grid.js."""

    @classmethod
    def setUpClass(cls):
        cls.gp = _load_pixels()
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def write(self, name, data):
        path = Path(self.tmp.name) / name
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return str(path)

    def page_png(self, dpr=1, pixel=canvas):
        size = int(320 * dpr)
        return encode_png(size, size, lambda x, y: pixel(x / dpr, y / dpr), row_filter=4)

    def run_cli(self, *args):
        done = subprocess.run([sys.executable, "-I", str(SCRIPTS / "grid_pixels.py"), *args], capture_output=True,
                              text=True, timeout=120, env={})
        return done.returncode, json.loads(done.stdout)

    def test_every_colour_type_and_row_filter_decodes_to_the_same_pixels(self):
        def pixel(x, y):
            return (x * 40 % 256, y * 60 % 256, (x + y) * 25 % 256, 255)

        def grey(x, y):
            return ((x * 40 + y) % 256,) * 3 + (255,)

        expected = self.gp.decode_png(encode_png(6, 5, pixel))[2]
        for colour in (2, 6, 3):
            for row_filter in range(5):
                with self.subTest(colour=colour, row_filter=row_filter):
                    self.assertEqual(self.gp.decode_png(encode_png(6, 5, pixel, colour, row_filter))[2], expected)
        expected_grey = self.gp.decode_png(encode_png(6, 5, grey))[2]
        for colour in (0, 4):
            with self.subTest(colour=colour):
                self.assertEqual(self.gp.decode_png(encode_png(6, 5, grey, colour, 4))[2], expected_grey)

    def test_alpha_is_composed_on_white(self):
        rows = self.gp.decode_png(encode_png(2, 1, lambda x, y: (0, 0, 0, 0 if x else 255), colour=6))[2]
        self.assertEqual((rows[0][0][0], rows[0][0][1]), (0, 255))

    def test_unsupported_or_unsafe_input_is_refused_with_a_reason(self):
        good = encode_png(4, 4, lambda x, y: WHITE)
        cases = {
            "not a PNG": b"GIF89a" + good[6:],
            "bad CRC": good[:30] + bytes([good[30] ^ 1]) + good[31:],
            "bit depth 16": encode_png(4, 4, lambda x, y: WHITE, depth=16),
            "interlaced": encode_png(4, 4, lambda x, y: WHITE, interlace=1),
            "does not match the header": encode_png(4, 4, lambda x, y: WHITE, extra=b"\0" * 4096),
        }
        for reason, data in cases.items():
            with self.subTest(reason=reason), self.assertRaises(self.gp.Refused) as caught:
                self.gp.decode_png(data)
            self.assertIn(reason.split()[-1], str(caught.exception))
        huge = good[:16] + struct.pack(">II", 20000, 20000) + good[24:29]
        huge = huge[:12] + huge[12:29] + struct.pack(">I", zlib.crc32(huge[12:29]) & 0xFFFFFFFF) + good[33:]
        with self.assertRaises(self.gp.Refused) as caught:
            self.gp.decode_png(huge)
        self.assertIn("size limit", str(caught.exception))
        with self.assertRaises(self.gp.Refused):
            self.gp.read_bounded(self.write("big.png", good), 10)
        with self.assertRaises(self.gp.Refused):
            self.gp.read_bounded(self.tmp.name, 10)

    def check_page(self, out):
        self.assertTrue(out["ok"], out)
        found = {(f["axis"], f["kind"], f["at"]): (f["nearest"], f["severity"]) for f in out["findings"]}
        self.assertEqual(found, {
            ("x", "edge", 101): (104, "medium"), ("x", "edge", 157): (160, "medium"),
            ("y", "edge", 220): (224, "medium"), ("y", "line", 300): (304, "medium"),
            ("x", "text", 200): (192, "medium")})
        self.assertEqual(out["counts"]["text"], 2, "the block at 130 sits within a glyph's bearing of the major at 128")

    def test_profile_mode_finds_off_grid_edges_rules_and_text_blocks(self):
        profile = self.write("profile.json", {"base": 8, "majors": [64 * i for i in range(6)], "canvasWidth": 320})
        code, out = self.run_cli("--png", self.write("page.png", self.page_png()), "--profile", profile)
        self.assertEqual(code, 0)
        self.check_page(out)
        self.assertFalse(out["crossCheck"]["ran"])

    def test_a_2x_capture_gives_the_same_root_positions(self):
        profile = self.write("profile2.json", {"base": 8, "majors": [64 * i for i in range(6)], "canvasWidth": 320})
        code, out = self.run_cli("--png", self.write("page2.png", self.page_png(2)), "--profile", profile)
        self.assertEqual((code, out["image"]["dpr"]), (0, 2))
        self.check_page(out)

    def grid_output(self, boxes, text=(), width=320, ink=()):
        return {"snippet": "grid", "ok": True, "devicePixelRatio": 1, "viewport": {"width": width, "height": 320},
                "profile": {"base": 8, "lineStep": 8, "margin": 0, "majors": [64 * i for i in range(6)]},
                "root": {"left": 0, "top": 0, "width": 320, "height": 320, "scale": 1},
                "edges": {"boxes": list(boxes), "text": list(text), "ink": list(ink)}}

    def test_cross_check_reports_agreement_disagreement_and_one_sided_edges(self):
        def pixel(x, y):
            if 64 <= x < 192 and 40 <= y < 120:
                return (30, 90, 200, 255)
            if 104 <= x < 160 and 160 <= y < 216:
                return (200, 60, 60, 255)
            if 240 <= x < 280 and 240 <= y < 280:
                return (20, 160, 60, 255)
            return WHITE
        grid = self.grid_output([
            {"id": "blue", "left": 64, "top": 40, "right": 192, "bottom": 120},
            {"id": "red", "left": 102.5, "top": 160, "right": 158.5, "bottom": 216},
            {"id": "ghost", "left": 16, "top": 256, "right": 48, "bottom": 288}])
        code, out = self.run_cli("--png", self.write("cross.png", encode_png(320, 320, pixel)),
                                 "--grid", self.write("grid.json", grid))
        self.assertEqual(code, 0, out)
        items = {(i["axis"], i["at"]): (i["status"], (i.get("element") or {}).get("id")) for i in out["crossCheck"]["items"]}
        self.assertEqual(items[("x", 104)], ("disagree", "red"), "code says 102.5, the pixels show 104, on the grid")
        self.assertEqual(items[("x", 240)], ("pixels-only", None))
        self.assertGreaterEqual(out["crossCheck"]["agree"], 4)
        self.assertEqual(out["crossCheck"]["codeOnly"], 4, "the ghost box paints nothing the capture shows")
        self.assertTrue(all(i["element"]["id"] == "ghost" for i in out["crossCheck"]["codeOnlySample"]))

    def test_glyph_edges_inside_text_areas_and_raised_letters_are_not_read_as_edges(self):
        def pixel(x, y):
            if 64 <= x < 68 and 40 <= y < 100:
                return (10, 10, 10, 255)
            for top in (140, 162):
                if top <= y < top + 4 and x in (171, 190, 209):
                    return (10, 10, 10, 255)
                if top + 4 <= y < top + 12 and 160 <= x < 230 and int(x) % 6 != 5:
                    return (10, 10, 10, 255)
            return WHITE
        grid = self.grid_output([], [], ink=[{"left": 64, "top": 40, "right": 120, "bottom": 100}])
        code, out = self.run_cli("--png", self.write("glyphs.png", encode_png(320, 320, pixel)),
                                 "--grid", self.write("glyphs.json", grid))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["counts"]["maskedAsText"], 2, "a tall stem inside a text area is a glyph, not a box edge")
        texts = {f["at"] for f in out["findings"] + out["crossCheck"]["items"] if f["kind"] == "text"}
        self.assertEqual((texts, out["counts"]["text"]), ({160}, 1),
                         "two lines start at 160; the raised strokes above them are not line starts")

    def test_a_border_is_graded_at_the_edge_the_code_names(self):
        def pixel(x, y):
            if 40 <= x < 162 and 40 <= y < 120:
                return (200, 210, 230, 255) if x in (40, 161) or y in (40, 119) else (240, 244, 250, 255)
            return WHITE
        grid = self.grid_output([{"id": "card", "left": 40, "top": 40, "right": 162, "bottom": 120}])
        code, out = self.run_cli("--png", self.write("border.png", encode_png(320, 320, pixel)),
                                 "--grid", self.write("border.json", grid))
        self.assertEqual(code, 0, out)
        right = [f for f in out["findings"] if f["axis"] == "x"]
        self.assertEqual([(f["kind"], f["at"], f["nearest"], f["code"]) for f in right], [("line", 162, 160, "agree")])
        self.assertEqual((out["crossCheck"]["disagree"], out["crossCheck"]["codeOnly"]), (0, 0))

    def test_a_capture_that_does_not_match_the_measured_viewport_is_refused(self):
        grid = self.write("grid-wide.json", self.grid_output([], width=1440))
        code, out = self.run_cli("--png", self.write("narrow.png", self.page_png()), "--grid", grid)
        self.assertEqual((code, out["ok"]), (2, False))
        self.assertIn("capture the same viewport", out["reason"])

    def test_a_saved_grid_js_string_is_read_as_its_json(self):
        grid = self.write("grid-string.json", json.dumps(self.grid_output([])))
        code, out = self.run_cli("--png", self.write("plain.png", self.page_png()), "--grid", grid)
        self.assertEqual(code, 0, out)

    def test_analyser_reads_only_and_uses_the_standard_library(self):
        text = (SCRIPTS / "grid_pixels.py").read_text(encoding="utf-8")
        imports = set(re.findall(r"(?m)^(?:import|from) (\w+)", text))
        self.assertEqual(imports, {"argparse", "bisect", "json", "math", "os", "stat", "struct", "sys", "zlib"})
        self.assertNotRegex(text, r"(?<![.\w])open\(|subprocess|socket|urllib|http|os\.write|os\.remove|os\.unlink|O_WRONLY|O_RDWR|"
                                  r"O_CREAT|write_bytes|write_text")
        self.assertIn("os.O_RDONLY", text)

class GridProfile(unittest.TestCase):
    """grid_profile.py on small generated repositories: what it detects, what it reads and the profile per width."""

    def repo(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, text in files.items():
            path = Path(tmp.name) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return tmp.name

    def run_cli(self, *args):
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / "grid_profile.py"), *args],
                              capture_output=True, text=True, timeout=60, env={})
        return done.returncode, json.loads(done.stdout)

    def test_bootstrap_gives_twelve_columns_inside_the_centred_container(self):
        repo = self.repo({"package.json": json.dumps({"dependencies": {"bootstrap": "5.3.9"}})})
        code, out = self.run_cli("--repo", repo, "--width", "1280")
        self.assertEqual((code, out["framework"], out["source"]), (0, "bootstrap", "package.json"))
        prof = out["profile"]
        self.assertEqual((prof["breakpoint"], prof["columns"], prof["container"], prof["gutter"]), ("xl", 12, 1140, 24))
        self.assertEqual(prof["majors"][:2], [82.0, 177.0])
        self.assertEqual((prof["root"], prof["base"], prof["frameworkBase"], prof["scale"]), ("html", 4, 4, [4, 8, 16, 24, 48]))
        _, small = self.run_cli("--repo", repo, "--width", "400")
        self.assertEqual((small["profile"]["breakpoint"], small["profile"]["container"], small["profile"]["majors"][0]),
                         ("xs", 400, 12.0))

    def test_bootstrap_sass_overrides_are_read(self):
        repo = self.repo({"src/main.scss": "$grid-columns: 16;\n$grid-gutter-width: 2rem;\n"
                                           "$grid-breakpoints: (xs: 0, md: 700px, xl: 1100px);\n"
                                           "$container-max-widths: (md: 680px, xl: 1080px);\n"
                                           '@import "bootstrap/scss/bootstrap";\n'})
        _, out = self.run_cli("--repo", repo, "--width", "1280")
        prof = out["profile"]
        self.assertEqual((prof["columns"], prof["gutter"], prof["breakpoint"], prof["container"]), (16, 32, "xl", 1080))
        self.assertEqual(prof["majors"][0], 116.0)

    def test_tailwind_v4_theme_is_read_and_has_no_column_majors(self):
        repo = self.repo({"app/app.css": '@import "tailwindcss";\n@theme { --breakpoint-3xl: 120rem; --spacing: 0.25rem; }\n'})
        _, out = self.run_cli("--repo", repo, "--width", "1920")
        self.assertEqual((out["framework"], out["overrides"]), ("tailwind", {"base": 4, "breakpoints": {"3xl": 1920}}))
        self.assertEqual((out["profile"]["breakpoint"], out["profile"]["container"], out["profile"]["majors"]),
                         ("3xl", 1920, None))
        self.assertTrue(any("no column grid" in u for u in out["uncertain"]))

    def test_tailwind_config_in_javascript_is_found_and_its_overrides_marked_uncertain(self):
        repo = self.repo({"tailwind.config.js": "module.exports = { theme: { screens: { tablet: '700px' } } }"})
        _, out = self.run_cli("--repo", repo)
        self.assertEqual(out["framework"], "tailwind")
        self.assertTrue(any("JavaScript" in u for u in out["uncertain"]))

    def test_carbon_gives_the_2x_grid(self):
        repo = self.repo({"package.json": json.dumps({"devDependencies": {"@carbon/react": "1"}})})
        _, out = self.run_cli("--repo", repo, "--width", "1280")
        prof = out["profile"]
        self.assertEqual((prof["breakpoint"], prof["columns"], prof["majors"][:2]), ("lg", 16, [32.0, 110.0]))
        _, wide = self.run_cli("--repo", repo, "--width", "1800")
        self.assertEqual((wide["profile"]["breakpoint"], wide["profile"]["container"], wide["profile"]["majors"][0]),
                         ("max", 1584, 148.0))

    def test_two_frameworks_need_a_choice_and_none_found_gives_no_profile(self):
        both = self.repo({"package.json": json.dumps({"dependencies": {"bootstrap": "5", "tailwindcss": "4"}})})
        _, out = self.run_cli("--repo", both, "--width", "1280")
        self.assertEqual((out["framework"], set(out["found"])), (None, {"bootstrap", "tailwind"}))
        self.assertNotIn("profile", out)
        _, forced = self.run_cli("--repo", both, "--width", "1280", "--framework", "bootstrap")
        self.assertEqual(forced["profile"]["columns"], 12)
        _, empty = self.run_cli("--repo", self.repo({"README.md": "plain"}), "--width", "1280")
        self.assertEqual((empty["framework"], empty["found"]), (None, {}))

    def test_dependency_folders_and_symbolic_links_are_not_read(self):
        outside = self.repo({"package.json": json.dumps({"dependencies": {"bootstrap": "5"}})})
        repo = self.repo({"node_modules/x/package.json": json.dumps({"dependencies": {"bootstrap": "5"}})})
        os.symlink(outside, Path(repo) / "linked")
        os.symlink(Path(outside) / "package.json", Path(repo) / "package.json")
        _, out = self.run_cli("--repo", repo)
        self.assertEqual(out["found"], {})

    def test_the_profile_names_its_framework_and_centres_on_the_layout_width(self):
        repo = self.repo({"package.json": json.dumps({"dependencies": {"bootstrap": "5.3.9"}})})
        _, out = self.run_cli("--repo", repo, "--width", "1280", "--layout-width", "1265")
        prof = out["profile"]
        self.assertEqual((prof["framework"], prof["surface"]), ("bootstrap", "web"))
        self.assertEqual(prof["majors"][0], (1265 - 1140) / 2 + 12)

    def test_out_of_range_values_fall_back_to_the_defaults_and_hostile_input_returns_fast(self):
        repo = self.repo({"src/main.scss": "$grid-columns: 100000;\n$grid-gutter-width: 99999px;\n"
                                           "$container-max-widths: (xl: 99999px);\n"
                                           '@import "bootstrap/scss/bootstrap";\n',
                          "src/a.css": '@import "tailwindcss";\n@theme {' + " --breakpoint-x:" * 20000 + "\n"
                                       + "$grid-breakpoints:" + " (" * 20000,
                          "src/b.scss": "$grid-breakpoints: (" + "a" * 30000,
                          "package.json": "[" * 100000 + "]" * 100000})
        started = time.monotonic()
        code, out = self.run_cli("--repo", repo, "--width", "1280", "--framework", "bootstrap")
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((code, out["profile"]["columns"], out["profile"]["gutter"], out["profile"]["container"]),
                         (0, 12, 24, 1140))
        self.assertTrue(any("outside" in u for u in out["uncertain"]))
        self.assertTrue(any("package.json" in u for u in out["uncertain"]))

    def test_an_unreadable_file_is_skipped_not_fatal(self):
        repo = self.repo({"package.json": json.dumps({"dependencies": {"bootstrap": "5.3.9"}}), "src/locked.scss": "x"})
        locked = Path(repo) / "src/locked.scss"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o600)
        if os.access(locked, os.R_OK):
            self.skipTest("running with privileges that read any file")
        code, out = self.run_cli("--repo", repo, "--width", "1280")
        self.assertEqual((code, out["framework"]), (0, "bootstrap"))
        self.assertTrue(any("could not be read" in u for u in out["uncertain"]))

    def test_bad_arguments_are_refused(self):
        code, out = self.run_cli("--repo", "/nonexistent-folder-for-grid-test", "--width", "1280")
        self.assertEqual((code, out["ok"]), (2, False))
        code, out = self.run_cli("--repo", self.repo({}), "--width", "50")
        self.assertEqual((code, out["ok"]), (2, False))

    def test_profile_script_reads_only_and_uses_the_standard_library(self):
        source = (SCRIPTS / "grid_profile.py").read_text(encoding="utf-8")
        imports = set(re.findall(r"^import (\w+)", source, re.M)) | set(re.findall(r"^from (\w+)", source, re.M))
        self.assertEqual(imports, {"argparse", "json", "os", "re", "stat", "sys"})
        self.assertNotIn("O_WRONLY", source)
        self.assertNotIn("open(", source.replace("os.open(", ""))


class GridPacket(unittest.TestCase):
    """grid_packet.py: the packet a vision model judges, and the reconciliation of its answer with the measurements."""

    GRID = {"snippet": "grid", "ok": True, "profile": {"base": 8, "majors": [64, 128]},
            "root": {"left": 0, "top": 0, "width": 320, "height": 320, "scale": 1}, "devicePixelRatio": 2,
            "results": [{"rule": "grid-box", "severity": "medium", "element": {"tag": "div", "id": "off", "class": None}}],
            # The shape grid.js prints: boxes as left, top, right, bottom; text as left, top, bottom.
            "edges": {"boxes": [{"tag": "div", "id": "off", "class": None, "left": 101, "top": 160, "right": 157, "bottom": 220},
                                {"tag": "div", "id": "on", "class": None, "left": 64, "top": 40, "right": 192, "bottom": 120}],
                      "text": [{"tag": "p", "id": "copy", "class": None, "left": 64, "top": 240, "bottom": 264, "lines": 1}],
                      "ink": []}}
    PIXELS = {"ok": True, "findings": [{"rule": "pixel-edge", "severity": "medium", "axis": "y", "kind": "line",
                                         "at": 300, "span": [0, 320], "code": "pixels-only"}],
              "crossCheck": {"ran": True}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        png = encode_png(4, 4, lambda x, y: (255, 255, 255, 255))
        for name, data in (("on.png", png), ("off.png", png), ("grid.json", json.dumps(self.GRID)),
                           ("pixels.json", json.dumps(self.PIXELS)), ("small.png", encode_png(2, 2, lambda x, y: WHITE))):
            (self.dir / name).write_bytes(data if isinstance(data, bytes) else data.encode())

    def run_cli(self, *args):
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / "grid_packet.py"), *args],
                              capture_output=True, text=True, timeout=60, env={})
        return done.returncode, json.loads(done.stdout)

    def build(self, out="packet"):
        d = self.dir
        return self.run_cli("build", "--width", "320", "--overlay", str(d / "on.png"), "--plain", str(d / "off.png"),
                            "--grid", str(d / "grid.json"), "--pixels", str(d / "pixels.json"), "--out", str(d / out))

    def reconcile(self, findings, family="codex", width=320, extra=()):
        answer = {"reviewer": {"family": family, "model": "synthetic-vision-1"}, "width": width, "findings": findings}
        (self.dir / "vision.json").write_text(json.dumps(answer), encoding="utf-8")
        return self.run_cli("reconcile", "--packet", str(self.dir / "packet" / "packet-320.json"),
                            "--vision", str(self.dir / "vision.json"), *extra)

    def test_build_writes_one_packet_with_images_measurements_and_the_brief(self):
        code, out = self.build()
        self.assertEqual((code, out["measured"]), (0, 2))
        packet = json.loads(Path(out["packet"]).read_text(encoding="utf-8"))
        self.assertEqual(packet["packet"], "fnl-grid-review")
        self.assertEqual(len(packet["images"]["overlay"]["sha256"]), 64)
        self.assertEqual([(m["id"], m["source"], m["rect"]) for m in packet["measured"]],
                         [("M1", "code", [101, 160, 56, 60]), ("M2", "pixels", [0, 300, 320, 0])])
        self.assertEqual(packet["convert"]["dpr"], 2)
        self.assertIn("optical", packet["brief"])
        self.assertEqual(oct(os.stat(out["packet"]).st_mode & 0o777), "0o600")

    def test_build_refuses_a_used_folder_and_captures_of_different_sizes(self):
        self.build()
        code, out = self.build()
        self.assertEqual((code, out["ok"]), (2, False))
        d = self.dir
        code, out = self.run_cli("build", "--width", "320", "--overlay", str(d / "on.png"), "--plain", str(d / "small.png"),
                                 "--grid", str(d / "grid.json"), "--out", str(d / "other"))
        self.assertEqual(code, 2)
        self.assertIn("differ in size", out["reason"])
        code, out = self.run_cli("build", "--width", "320", "--overlay", str(d / "grid.json"), "--plain", str(d / "off.png"),
                                 "--grid", str(d / "grid.json"), "--out", str(d / "third"))
        self.assertIn("not a PNG", out["reason"])

    def test_reconcile_counts_agreement_keeps_disagreement_uncertain_and_vision_only_regions(self):
        self.build()
        code, out = self.reconcile([
            # image px at dpr 2: the off-grid box at root (101, 160)
            {"id": "V1", "kind": "alignment", "severity": "medium", "region": [200, 318, 116, 124], "claim": "Box sits off the column."},
            {"id": "V2", "kind": "alignment", "severity": "high", "region": [128, 80, 256, 160], "claim": "Card looks shifted."},
            {"id": "V3", "kind": "image", "severity": "medium", "region": [400, 400, 100, 100], "claim": "Photo crop is off the grid."},
            {"id": "V4", "kind": "spacing", "severity": "low", "region": [0, 590, 40, 20], "claim": "Rule is late.",
             "about": "M2", "verdict": "disagree"}])
        self.assertEqual(code, 0)
        by_vision = {f.get("vision"): f for f in out["findings"]}
        self.assertEqual((by_vision["V1"]["status"], by_vision["V1"]["measured"], by_vision["V1"]["evidence"]),
                         ("agree", ["M1"], "code+vision"))
        self.assertEqual((by_vision["V2"]["status"], by_vision["V2"]["severity"], by_vision["V2"]["uncertain"]),
                         ("disagree", "medium", True))
        self.assertEqual((by_vision["V3"]["status"], by_vision["V3"]["evidence"]), ("vision-only", "vision"))
        self.assertEqual((by_vision["V4"]["status"], by_vision["V4"]["measured"]), ("disagree", ["M2"]))
        self.assertEqual(out["counts"], {"agree": 1, "disagree": 2, "visionOnly": 1, "measuredOnly": 0})
        self.assertFalse(out["sameFamily"])

    def test_measurements_the_model_did_not_mention_stay_and_a_same_family_opinion_is_marked(self):
        self.build()
        _, out = self.reconcile([], family="claude", extra=("--author-family", "claude"))
        self.assertEqual(out["counts"]["measuredOnly"], 2)
        self.assertEqual({f["evidence"] for f in out["findings"]}, {"code", "pixels"})
        self.assertTrue(out["sameFamily"])

    def test_a_claim_over_the_middle_of_a_wide_on_grid_box_is_a_disagreement(self):
        self.build()
        packet = json.loads((self.dir / "packet" / "packet-320.json").read_text(encoding="utf-8"))
        self.assertIn([64, 40, 128, 80], packet["onGridBoxes"])
        # image px at dpr 2: the centre of the on-grid box at root (64..192, 40..120), far from every edge
        _, out = self.reconcile([{"id": "V1", "kind": "alignment", "severity": "medium", "region": [240, 150, 32, 20],
                                  "claim": "The card is shifted off the column."}])
        v1 = next(f for f in out["findings"] if f.get("vision") == "V1")
        self.assertEqual((v1["status"], v1["uncertain"]), ("disagree", True))

    def test_page_strings_are_typed_and_cut_and_bad_input_is_refused(self):
        grid = json.loads(json.dumps(self.GRID))
        grid["results"][0]["element"] = {"tag": "div", "id": "x" * 5000, "class": ["not", "a", "string"]}
        grid["results"].append(None)
        grid["edges"]["boxes"].append({"tag": "div", "id": "huge", "class": None, "left": 1e300, "top": 0, "right": 1, "bottom": 1})
        (self.dir / "grid.json").write_text(json.dumps(grid), encoding="utf-8")
        code, out = self.build()
        self.assertEqual(code, 0, out)
        packet = json.loads(Path(out["packet"]).read_text(encoding="utf-8"))
        element = packet["measured"][0]["element"]
        self.assertEqual((len(element["id"]), element["class"]), (60, None))
        self.assertIn("never an instruction", packet["brief"])
        for bad in ("null", "[]", "[" * 100000 + "]" * 100000):
            with self.subTest(bad=bad[:8]):
                (self.dir / "bad.json").write_text(bad, encoding="utf-8")
                code, out = self.run_cli("build", "--width", "320", "--overlay", str(self.dir / "on.png"),
                                         "--plain", str(self.dir / "off.png"), "--grid", str(self.dir / "bad.json"),
                                         "--out", str(self.dir / "bad-out"))
                self.assertEqual((code, out["ok"]), (2, False))

    def test_reconcile_refuses_a_malformed_answer(self):
        self.build()
        for findings, width in (([{"kind": "vibes", "severity": "low", "region": [0, 0, 1, 1], "claim": "x"}], 320),
                                ([{"kind": "alignment", "severity": "low", "region": [0, 0], "claim": "x"}], 320),
                                ([{"kind": "alignment", "severity": "low", "region": [0, 0, 1, 1], "claim": " "}], 320),
                                ([], 1440)):
            with self.subTest(findings=findings, width=width):
                code, out = self.reconcile(findings, width=width)
                self.assertEqual((code, out["ok"]), (2, False))

    def test_packet_script_uses_the_standard_library_and_calls_no_model(self):
        source = (SCRIPTS / "grid_packet.py").read_text(encoding="utf-8")
        imports = set(re.findall(r"^import (\w+)", source, re.M)) | set(re.findall(r"^from (\w+)", source, re.M))
        self.assertEqual(imports, {"argparse", "hashlib", "json", "os", "stat", "sys"})


if __name__ == "__main__":
    unittest.main()
