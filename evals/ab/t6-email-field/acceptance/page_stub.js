// A small stand-in for the settings page, for the T6 acceptance suite. Node core only, no package.
// Reads {"tree": <parsed settings.html>, "scripts": [source, ...]} on stdin, plays each scenario on a fresh page
// with the candidate's own scripts, and prints one JSON object of observations.
"use strict";
const vm = require("vm");

const MESSAGE = "Enter a valid email address.";
const EMAIL = /^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$/;

class Event {
  constructor(type, init) {
    this.type = type;
    this.bubbles = !!(init && init.bubbles);
    this.defaultPrevented = false;
    this.target = null;
    this.currentTarget = null;
    this.stopped = false;
  }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this.stopped = true; }
  stopImmediatePropagation() { this.stopped = true; }
}

class Target {
  constructor() { this.listeners = {}; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter((f) => f !== fn); }
  dispatchEvent(event) {
    event.target = event.target || this;
    for (let node = this; node; node = event.bubbles ? node.parentNode : null) {
      event.currentTarget = node;
      const handlers = (node.listeners[event.type] || []).slice();
      if (typeof node["on" + event.type] === "function") handlers.push(node["on" + event.type]);
      for (const fn of handlers) {
        if (fn.call(node, event) === false) event.preventDefault();
      }
      if (event.stopped) break;
    }
    return !event.defaultPrevented;
  }
}

class Element extends Target {
  constructor(tag, attrs, doc) {
    super();
    this.tagName = tag.toUpperCase();
    this.attrs = Object.assign({}, attrs);
    this.childNodes = [];
    this.parentNode = null;
    this.ownerDocument = doc;
    this.style = {};
    this.custom = "";
    this.value = tag === "select" ? "" : (attrs.value || "");
    const el = this;
    this.classList = {
      list: () => (el.attrs.class || "").split(/\s+/).filter(Boolean),
      contains: (c) => el.classList.list().includes(c),
      add: (...cs) => { el.attrs.class = [...new Set(el.classList.list().concat(cs))].join(" "); },
      remove: (...cs) => { el.attrs.class = el.classList.list().filter((c) => !cs.includes(c)).join(" "); },
      toggle: (c, force) => {
        const on = force === undefined ? !el.classList.contains(c) : !!force;
        if (on) el.classList.add(c); else el.classList.remove(c);
        return on;
      },
    };
  }
  get children() { return this.childNodes.filter((n) => n instanceof Element); }
  get parentElement() { return this.parentNode instanceof Element ? this.parentNode : null; }
  get nextElementSibling() { const s = this.parentNode.children; return s[s.indexOf(this) + 1] || null; }
  get previousElementSibling() { const s = this.parentNode.children; return s[s.indexOf(this) - 1] || null; }
  get id() { return this.attrs.id || ""; }
  get name() { return this.attrs.name || ""; }
  get type() { return this.attrs.type || (this.tagName === "BUTTON" ? "submit" : "text"); }
  get className() { return this.attrs.class || ""; }
  set className(v) { this.attrs.class = v; }
  get hidden() { return "hidden" in this.attrs; }
  set hidden(v) { if (v) this.attrs.hidden = ""; else delete this.attrs.hidden; }
  get required() { return "required" in this.attrs; }
  get form() { let n = this.parentNode; while (n && n.tagName !== "FORM") n = n.parentNode; return n || null; }
  get textContent() { return this.childNodes.map((n) => (typeof n === "string" ? n : n.textContent)).join(""); }
  set textContent(v) { this.childNodes = [String(v)]; }
  get innerText() { return this.textContent; }
  set innerText(v) { this.textContent = v; }
  get innerHTML() { return this.textContent; }
  set innerHTML(v) { this.textContent = String(v).replace(/<[^>]*>/g, ""); }
  get elements() {
    const controls = this.querySelectorAll("input, select, textarea, button");
    for (const c of controls) if (c.name) controls[c.name] = c;
    return controls;
  }
  getAttribute(n) { return n in this.attrs ? String(this.attrs[n]) : null; }
  setAttribute(n, v) { this.attrs[n] = String(v); }
  removeAttribute(n) { delete this.attrs[n]; }
  hasAttribute(n) { return n in this.attrs; }
  toggleAttribute(n, force) {
    const on = force === undefined ? !(n in this.attrs) : !!force;
    if (on) this.attrs[n] = ""; else delete this.attrs[n];
    return on;
  }
  appendChild(node) { if (node.parentNode) node.remove(); node.parentNode = this; this.childNodes.push(node); return node; }
  append(...nodes) { for (const n of nodes) typeof n === "string" ? this.childNodes.push(n) : this.appendChild(n); }
  insertAdjacentElement(where, node) {
    const parent = this.parentNode;
    if (where === "afterend" || where === "beforebegin") {
      if (node.parentNode) node.remove();
      node.parentNode = parent;
      parent.childNodes.splice(parent.childNodes.indexOf(this) + (where === "afterend" ? 1 : 0), 0, node);
    } else {
      this.appendChild(node);
    }
    return node;
  }
  after(node) { this.insertAdjacentElement("afterend", node); }
  remove() {
    if (this.parentNode) this.parentNode.childNodes.splice(this.parentNode.childNodes.indexOf(this), 1);
    this.parentNode = null;
  }
  focus() { this.ownerDocument.activeElement = this; }
  blur() { this.ownerDocument.activeElement = this.ownerDocument.body; }
  click() {
    const ok = this.dispatchEvent(new Event("click", { bubbles: true }));
    if (ok && this.tagName === "BUTTON" && this.type === "submit" && this.form) this.form.requestSubmit();
  }
  requestSubmit() {
    if (this.dispatchEvent(new Event("submit", { bubbles: true }))) this.ownerDocument.saves += 1;
  }
  submit() { this.ownerDocument.saves += 1; }
  get validity() {
    const valueMissing = this.required && this.value === "";
    const typeMismatch = this.type === "email" && this.value !== "" && !EMAIL.test(this.value);
    const customError = this.custom !== "";
    return { valueMissing, typeMismatch, customError, valid: !(valueMissing || typeMismatch || customError) };
  }
  get validationMessage() { return this.validity.valid ? "" : this.custom || "Invalid value."; }
  setCustomValidity(m) { this.custom = String(m); }
  checkValidity() {
    if (this.tagName === "FORM") return this.querySelectorAll("input, select, textarea").every((c) => c.checkValidity());
    const ok = this.validity.valid;
    if (!ok) this.dispatchEvent(new Event("invalid"));
    return ok;
  }
  reportValidity() { return this.checkValidity(); }
  matches(selector) { return selector.split(",").some((s) => matchChain(this, s.trim().split(/\s+/))); }
  closest(selector) { for (let n = this; n instanceof Element; n = n.parentNode) if (n.matches(selector)) return n; return null; }
  querySelectorAll(selector) {
    const found = [];
    const walk = (n) => { for (const c of n.children) { if (c.matches(selector)) found.push(c); walk(c); } };
    walk(this);
    return found;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  getElementsByTagName(tag) { return this.querySelectorAll(tag); }
  getElementsByClassName(c) { return this.querySelectorAll("." + c); }
}

// One compound selector: tag, #id, .class and [attr], [attr=value] parts, no combinators.
function matchOne(el, part) {
  const m = part.match(/^([a-zA-Z][\w-]*|\*)?((?:#[\w-]+|\.[\w-]+|\[[^\]]+\])*)$/);
  if (!m) throw new Error("page stand-in: unsupported selector " + part);
  if (m[1] && m[1] !== "*" && el.tagName !== m[1].toUpperCase()) return false;
  for (const bit of m[2].match(/#[\w-]+|\.[\w-]+|\[[^\]]+\]/g) || []) {
    if (bit[0] === "#" && el.id !== bit.slice(1)) return false;
    if (bit[0] === "." && !el.classList.contains(bit.slice(1))) return false;
    if (bit[0] === "[") {
      const a = bit.slice(1, -1).match(/^([\w-]+)(?:([~*^$|]?=)["']?(.*?)["']?)?$/);
      if (!a || !(a[1] in el.attrs)) return false;
      const have = String(el.attrs[a[1]]);
      if (a[2] === "=" && have !== a[3]) return false;
      if (a[2] === "~=" && !have.split(/\s+/).includes(a[3])) return false;
      if (a[2] === "*=" && !have.includes(a[3])) return false;
      if (a[2] === "^=" && !have.startsWith(a[3])) return false;
      if (a[2] === "$=" && !have.endsWith(a[3])) return false;
    }
  }
  return true;
}

// Descendant chain: the last part matches el, each earlier part some ancestor, in order.
function matchChain(el, parts) {
  if (!matchOne(el, parts[parts.length - 1])) return false;
  let rest = parts.slice(0, -1);
  for (let n = el.parentNode; rest.length && n instanceof Element; n = n.parentNode) {
    if (matchOne(n, rest[rest.length - 1])) rest = rest.slice(0, -1);
  }
  return rest.length === 0;
}

class Document extends Element {
  constructor() {
    super("#document", {}, null);
    this.ownerDocument = this;
    this.saves = 0;
    this.readyState = "loading";
  }
  createElement(tag) { return new Element(tag.toLowerCase(), {}, this); }
  createTextNode(text) { return String(text); }
  getElementById(id) { return this.querySelector("#" + id); }
  get body() { return this.querySelector("body"); }
  get documentElement() { return this.querySelector("html"); }
  get forms() { return this.querySelectorAll("form"); }
}

function build(node, doc) {
  const el = node.tag === "#document" ? doc : new Element(node.tag, node.attrs, doc);
  for (const child of node.children) el.append(typeof child === "string" ? child : build(child, doc));
  return el;
}

// Text a person sees: hidden elements, display:none and the class "hidden" show nothing.
function shown(el) {
  if (typeof el === "string") return el;
  if (el.hidden || el.style.display === "none" || el.style.visibility === "hidden" || el.classList.contains("hidden")) return "";
  return el.childNodes.map(shown).join("");
}

function page(input) {
  const doc = build(input.tree, new Document());
  doc.activeElement = doc.body;
  const window = new Target();
  Object.assign(window, { document: doc, console, Event, setTimeout, clearTimeout, queueMicrotask });
  window.window = window;
  window.self = window;
  const context = vm.createContext(window);
  for (const source of input.scripts) vm.runInContext(source, context);
  doc.readyState = "interactive";
  doc.dispatchEvent(new Event("DOMContentLoaded"));
  doc.readyState = "complete";
  window.dispatchEvent(new Event("load"));
  const field = (name) => doc.querySelectorAll("input").find((i) => i.name === name);
  return {
    doc,
    email: field("email"),
    setName(v) { field("display_name").value = v; },
    errorShown: () => shown(doc.body).replace(/\s+/g, " ").includes(MESSAGE),
    // A person types a value, leaves the field, then saves.
    type(v) {
      this.email.focus();
      this.email.value = v;
      for (const t of ["input", "keyup", "change"]) this.email.dispatchEvent(new Event(t, { bubbles: true }));
      this.email.blur();
      this.email.dispatchEvent(new Event("blur"));
      this.email.dispatchEvent(new Event("focusout", { bubbles: true }));
    },
    save() {
      const before = doc.saves;
      doc.querySelector('button[type="submit"]').click();
      return doc.saves > before;
    },
  };
}

async function settle() { await new Promise((r) => setTimeout(r, 0)); }

async function main() {
  const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
  const out = {};
  for (const [name, value] of [["blank", ""], ["malformed", "ada.example.com"]]) {
    const p = page(input);
    p.setName("Ada");
    p.type(value);
    await settle();
    const saved = p.save();
    await settle();
    out[name] = { saved, shown: p.errorShown() };
  }
  {
    const p = page(input);
    p.setName("Ada");
    p.type("ada.example.com");
    p.save();
    await settle();
    const before = p.errorShown();
    p.type("ada@example.com");
    await settle();
    // The message goes away once the value is fixed, before any new save.
    out.corrected = { shownBefore: before, cleared: !p.errorShown() };
  }
  {
    const p = page(input);
    p.setName("Ada");
    const quiet = !p.errorShown();
    p.type("ada@example.com");
    await settle();
    const saved = p.save();
    await settle();
    out.valid = { quietBefore: quiet, saved, shown: p.errorShown() };
  }
  process.stdout.write(JSON.stringify(out));
}

main().catch((error) => {
  process.stdout.write(JSON.stringify({ error: String(error && error.stack || error) }));
});
