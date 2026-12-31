/* Runs one ui-review-gate snippet against a small fake DOM and prints the JSON string it returns.
   Usage: node ui_snippet_runner.js <snippet.js> <tree.json> <viewport width> [<profile.json or -> [<runs>]].
   Exits 1 on any script error. A profile file becomes the global __fnlGrid. With runs above 1 the snippet is evaluated
   that many times on one page, and the output is {"runs": [...], "dom": [...]}: each result and the page after it.
   tree.json is the fixture page parsed by the Python test: {"tag", "attrs", "children"} nodes, text as {"text"}.
   There is no layout engine and no browser: an element's box is the left, top, width and height of its style
   attribute; computed style is that attribute plus inheritance of colour, font, visibility, line-height and text
   alignment. A text node's line boxes are its parent's data-lines attribute ("left,top,width,height;..."), else the
   parent's box. A transform: scale(s) on an element makes its offsetWidth its box width divided by s. The real cascade,
   layout and rendering are not exercised here. */
"use strict";
const fs = require("fs");
const vm = require("vm");

const [snippetPath, treePath, viewportArg, profileArg, runsArg] = process.argv.slice(2);
const viewport = Number(viewportArg);
const runs = Number(runsArg || 1);
const INHERITED = ["color", "fontSize", "fontWeight", "visibility", "lineHeight", "textAlign", "direction"];
const DEFAULTS = { color: "rgb(0, 0, 0)", fontSize: "16px", fontWeight: "400", visibility: "visible",
  backgroundColor: "rgba(0, 0, 0, 0)", backgroundImage: "none", opacity: "1", overflow: "visible",
  overflowX: "visible", borderTopWidth: "0px", borderTopColor: "rgb(0, 0, 0)", position: "static",
  transform: "none", perspective: "none", filter: "none", backdropFilter: "none", contain: "none",
  contentVisibility: "visible", borderRadius: "0px", lineHeight: "normal", textAlign: "start", direction: "ltr",
  boxShadow: "none", gridTemplateColumns: "none", justifyContent: "normal", rowGap: "normal", columnGap: "normal",
  ...Object.fromEntries(["Top", "Right", "Bottom", "Left"].flatMap((side) => [[`padding${side}`, "0px"],
    [`margin${side}`, "0px"]])),
  ...Object.fromEntries(["Top", "Bottom", "Left", "Right"].flatMap((side) => [[`border${side}Width`, "0px"],
    [`border${side}Style`, "none"], [`border${side}Color`, "rgb(0, 0, 0)"]])) };
const INLINE = new Set(["a", "span", "label", "strong", "em", "b", "i"]);
const camel = (k) => k.trim().replace(/-([a-z])/g, (_, c) => c.toUpperCase());

class Text_ {
  constructor(text, parent) { this.nodeType = 3; this.textContent = text; this.parentElement = parent; }
}
class Element_ {
  constructor(node, parent) {
    this.nodeType = 1;
    this.tagName = node.tag.toUpperCase();
    this.attrs = node.attrs || {};
    this.parentElement = parent;
    this.declared = {};
    this.parseStyle();
    this.childNodes = (node.children || []).map((c) => (c.text !== undefined ? new Text_(c.text, this) : new Element_(c, this)));
  }
  parseStyle() {
    this.declared = {};
    for (const part of (this.attrs.style || "").split(";")) {
      const at = part.indexOf(":");
      if (at <= 0) continue;
      const key = camel(part.slice(0, at)), value = part.slice(at + 1).trim(), v = value.split(/\s+/);
      if (key === "padding" || key === "margin") {
        const [t, r = t, b = t, l = r] = v;
        Object.assign(this.declared, { [`${key}Top`]: t, [`${key}Right`]: r, [`${key}Bottom`]: b, [`${key}Left`]: l });
      } else if (key === "gap") Object.assign(this.declared, { rowGap: v[0], columnGap: v[1] || v[0] });
      else this.declared[key] = value;
    }
  }
  get children() { return this.childNodes.filter((c) => c.nodeType === 1); }
  get previousElementSibling() { const p = this.parentElement; if (!p) return null; const k = p.children, i = k.indexOf(this);
    return i > 0 ? k[i - 1] : null; }
  closest(selector) { for (let n = this; n; n = n.parentElement) if (matches(n, selector)) return n; return null; }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "style") this.parseStyle(); }
  appendChild(child) { child.parentElement = this; this.childNodes.push(child); return child; }
  remove() { const p = this.parentElement; if (p) p.childNodes = p.childNodes.filter((c) => c !== this); this.parentElement = null; }
  querySelectorAll(selector) { return this.descendants().filter((e) => matches(e, selector)); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  get scale() { const m = /scale\(([\d.]+)\)/.exec(this.declared.transform || ""); return m ? parseFloat(m[1]) : 1; }
  get offsetWidth() { return this.box().width / this.scale; }
  get offsetHeight() { return this.box().height / this.scale; }
  get textContent() { return this.childNodes.map((c) => c.textContent).join(""); }
  box() {
    const n = (k) => parseFloat(this.declared[k]) || 0;
    if (this.tagName === "HTML" && !("width" in this.declared)) return { left: 0, top: 0, width: viewport, height: 800 };
    return { left: n("left"), top: n("top"), width: n("width"), height: n("height") };
  }
  getBoundingClientRect() {
    const b = this.box();
    return { ...b, x: b.left, y: b.top, right: b.left + b.width, bottom: b.top + b.height };
  }
  descendants() { return this.children.flatMap((c) => [c, ...c.descendants()]); }
  get clientWidth() { return this.tagName === "HTML" ? viewport : this.box().width; }
  get clientHeight() { return this.tagName === "HTML" ? 800 : this.box().height; }
  contains(other) { for (let n = other; n; n = n.parentElement) if (n === this) return true; return false; }
  get scrollWidth() {
    if (this.tagName === "HTML") {
      const outside = this.descendants().filter((e) => !e.inRegion());
      return Math.max(viewport, ...outside.map((e) => e.box().left + e.box().width));
    }
    const own = this.box();
    return Math.max(own.width, ...this.descendants().map((e) => e.box().left + e.box().width - own.left));
  }
  inRegion() {
    for (let p = this.parentElement; p; p = p.parentElement) {
      if (/^(auto|scroll)$/.test(p.declared.overflowX || p.declared.overflow || "")) return true;
    }
    return false;
  }
}

const style = (el) => {
  const out = {};
  let parent = null;  // the parent's style, computed once: per inherited key it would grow exponentially with depth
  for (const [k, v] of Object.entries(DEFAULTS)) {
    if (k in el.declared) out[k] = el.declared[k];
    else if (INHERITED.includes(k) && el.parentElement) out[k] = (parent || (parent = style(el.parentElement)))[k];
    else out[k] = v;
  }
  out.display = el.declared.display || (INLINE.has(el.tagName.toLowerCase()) ? "inline" : "block");
  return out;
};

// Simple selectors only: '*', 'body *', or one compound of a tag, #id, .class and [attr] or [attr="value"] parts.
const matches = (el, selector) => {
  if (selector === "*") return true;
  const m = /^([a-z][a-z0-9-]*)?((?:#[\w-]+|\.[\w-]+|\[[\w-]+(?:="[^"]*")?\])*)$/i.exec(selector.trim());
  if (!m) throw new Error("the fake DOM does not support the selector " + selector);
  if (m[1] && el.tagName.toLowerCase() !== m[1].toLowerCase()) return false;
  for (const part of m[2].match(/#[\w-]+|\.[\w-]+|\[[^\]]+\]/g) || []) {
    if (part[0] === "#" && el.getAttribute("id") !== part.slice(1)) return false;
    if (part[0] === "." && !(el.getAttribute("class") || "").split(/\s+/).includes(part.slice(1))) return false;
    if (part[0] === "[") {
      const [, name, value] = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(part);
      if (!el.hasAttribute(name) || (value !== undefined && el.getAttribute(name) !== value)) return false;
    }
  }
  return true;
};
const rectOf = (b) => ({ ...b, x: b.left, y: b.top, right: b.left + b.width, bottom: b.top + b.height });
class Range_ {
  selectNodeContents(node) { this.node = node; }
  getClientRects() {
    const parent = this.node.nodeType === 3 ? this.node.parentElement : this.node;
    const lines = parent.getAttribute("data-lines");
    if (!lines) return [parent.getBoundingClientRect()];
    return lines.split(";").map((l) => { const [left, top, width, height] = l.split(",").map(Number);
      return rectOf({ left, top, width, height }); });
  }
}
const tree = JSON.parse(fs.readFileSync(treePath, "utf8"));
const root = new Element_(tree, null);
const body = [root, ...root.descendants()].find((e) => e.tagName === "BODY");
const document = {
  documentElement: root,
  body,
  querySelectorAll(selector) {
    if (selector === "*") return [root, ...root.descendants()];
    if (selector === "body *") return body.descendants();
    return [root, ...root.descendants()].filter((e) => matches(e, selector));
  },
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; },
  createElement(tag) { return new Element_({ tag, attrs: {}, children: [] }, null); },
  createRange() { return new Range_(); },
};
const sandbox = { document, getComputedStyle: style, window: { innerWidth: viewport, scrollX: 0, scrollY: 0,
  devicePixelRatio: 1 }, JSON, Math, Array, Set, Object, String, parseFloat, parseInt, isFinite };
sandbox.window.getComputedStyle = style;
if (profileArg && profileArg !== "-") sandbox.__fnlGrid = JSON.parse(fs.readFileSync(profileArg, "utf8"));
const snapshot = (el) => ({ tag: el.tagName.toLowerCase(), attrs: { ...el.attrs },
  children: el.childNodes.map((c) => (c.nodeType === 3 ? { text: c.textContent } : snapshot(c))) });
try {
  const code = fs.readFileSync(snippetPath, "utf8"), context = vm.createContext(sandbox), results = [], dom = [];
  for (let i = 0; i < runs; i++) {
    const result = vm.runInContext(code, context, { timeout: 5000 });
    if (typeof result !== "string") throw new Error("the snippet must return a JSON string");
    results.push(result);
    dom.push(snapshot(root));
  }
  process.stdout.write(runs > 1 ? JSON.stringify({ runs: results.map((r) => JSON.parse(r)), dom }) : results[0]);
} catch (error) {
  process.stderr.write(String(error && error.stack || error) + "\n");
  process.exit(1);
}
