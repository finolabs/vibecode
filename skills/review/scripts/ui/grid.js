/* ui-review-gate grid snippet. One expression: pass the whole file to the host's page-evaluation tool.
   Read-only: no network, no storage, no navigation, no DOM change. Returns a JSON string.
   Reads the grid profile from the optional global __fnlGrid = { root, base, majors, margin, lineStep } (see
   references/grid.md); without it: the document root, base 8, no majors, margin 0, line step 4.
   Measures, in root pixels (viewport pixels divided by the root's scale, from the root's top-left corner):
   painted boxes off the base unit, spacing values off the base unit, line-heights off the line step, start-aligned
   text whose first line does not start on a major (only when the profile has majors), icon frames, and chart
   frames, text and ticks. Text aligned by CSS or centred by layout is exempt, and its container box is measured
   instead. Also returns the painted boxes, the text edges and the text areas, so scripts/grid_pixels.py can
   cross-check a screenshot and tell a glyph's edge from a box edge. */
(() => {
  const LIMIT = 300, ICON = 48;
  const g = globalThis.__fnlGrid, given = !!g && typeof g === "object";
  const pos = (v, d) => (typeof v === "number" && isFinite(v) && v > 0 ? v : d);
  const profile = { root: given && typeof g.root === "string" ? g.root : null, base: pos(given && g.base, 8),
    margin: given && typeof g.margin === "number" && isFinite(g.margin) && g.margin >= 0 ? g.margin : 0,
    lineStep: pos(given && g.lineStep, 4), source: given ? "global" : "default",
    framework: given && typeof g.framework === "string" ? g.framework.slice(0, 20) : null,
    frameworkBase: pos(given && g.frameworkBase, null), container: pos(given && g.container, null),
    surface: given && (g.surface === "web" || g.surface === "canvas") ? g.surface : null,
    scale: given && Array.isArray(g.scale) ? g.scale.filter((n) => typeof n === "number" && n > 0).slice(0, 40) : [] };
  const r2 = (v) => Math.round(v * 100) / 100;
  let root = null;
  try { root = profile.root ? document.querySelector(profile.root) : document.documentElement; } catch (e) { root = null; }
  if (!root) return JSON.stringify({ snippet: "grid", ok: false, reason: "no element matches the grid root", profile });
  if (!profile.surface) profile.surface = profile.lineStep === 8 ? "canvas" : "web";
  const web = profile.surface === "web";
  const rr = root.getBoundingClientRect();
  if (!(rr.width > 0 && rr.height > 0)) return JSON.stringify({ snippet: "grid", ok: false, reason: "the grid root has no box", profile });
  const scale = root.offsetWidth > 0 ? rr.width / root.offsetWidth : 1;
  let majors = null, majorsSource = null, uncertain = false;
  const raw = given ? g.majors : null;
  if (Array.isArray(raw)) {
    majors = raw.filter((n) => typeof n === "number" && isFinite(n)).slice(0, 400).sort((a, b) => a - b);
    majorsSource = "list";
  } else if (raw === "columns") {
    const s = getComputedStyle(root);
    const tracks = String(s.gridTemplateColumns || "").split(/\s+/).map(parseFloat).filter((n) => isFinite(n));
    majorsSource = "columns";
    if (tracks.length) {
      const px = (k) => parseFloat(s[k]) || 0;
      const gap = px("columnGap"), start = px("borderLeftWidth") + px("paddingLeft");
      const inner = root.offsetWidth - start - px("borderRightWidth") - px("paddingRight");
      const free = Math.max(0, inner - tracks.reduce((a, b) => a + b, 0) - gap * (tracks.length - 1));
      const jc = String(s.justifyContent || "normal");
      let x = start + (/center/.test(jc) ? free / 2 : /(^|\s)(end|flex-end|right)$/.test(jc) ? free : 0);
      if (/space-/.test(jc)) uncertain = true;
      majors = [];
      for (const t of tracks) { majors.push(r2(x)); x += t + gap; }
    } else uncertain = true;
  }
  const X = (v) => (v - rr.left) / scale, Y = (v) => (v - rr.top) / scale;
  const grade = (v, step) => {
    const n = Math.round(v / step) * step, off = Math.abs(v - n);
    return off <= 0.01 ? null : { at: r2(v), nearest: r2(n), off: r2(off), subpixel: off <= 0.5 };
  };
  const sev = (offs) => (Object.values(offs).some((o) => !o.subpixel && !o.onScale) ? "medium" : "low");
  const onScale = (v) => profile.scale.some((n) => Math.abs(n - v) <= 0.01)
    || (!!profile.frameworkBase && Math.abs(v / profile.frameworkBase - Math.round(v / profile.frameworkBase)) * profile.frameworkBase <= 0.01);
  const alpha = (c) => { const m = /rgba?\(([^)]+)\)/.exec(c || ""); if (!m) return 0;
    const p = m[1].split(/[ ,/]+/).filter(Boolean); return p.length > 3 ? parseFloat(p[3]) : 1; };
  const visible = (s, r) => s.display !== "none" && s.visibility !== "hidden" && parseFloat(s.opacity) > 0
    && r.width > 0 && r.height > 0;
  const SIDES = ["Top", "Right", "Bottom", "Left"];
  const painted = (s) => alpha(s.backgroundColor) > 0 || (s.backgroundImage || "none") !== "none"
    || (s.boxShadow || "none") !== "none" || SIDES.some((S) => parseFloat(s[`border${S}Width`]) > 0
    && s[`border${S}Style`] !== "none" && alpha(s[`border${S}Color`]) > 0);
  const describe = (el) => ({ tag: el.tagName.toLowerCase(), id: el.getAttribute("id") || null,
    class: (el.getAttribute("class") || "").slice(0, 60) || null });
  const tagOf = (el) => el.tagName.toLowerCase();
  const results = [], boxes = [], texts = [], ink = [], counts = { medium: 0, low: 0 }, measured = new Set(), heights = {};
  let capped = false;
  const add = (r) => { if (results.length >= LIMIT) { capped = true; return; } counts[r.severity]++; results.push(r); };
  const offsOf = (vals, step) => { const o = {}; for (const k of Object.keys(vals)) { const d = grade(vals[k], step);
    if (d) o[k] = d; } return o; };
  const prevElement = (el) => { let n = el.previousElementSibling; while (n && !visible(getComputedStyle(n), n.getBoundingClientRect()))
    n = n.previousElementSibling; return n; };
  /* On a fixed canvas every box is placed on the grid. On the web, layout sizes are fluid, content-sized or
     centred, so only a first child's offset from its parent's content edge is graded; sizes and later siblings'
     positions follow from spacing values, which the spacing check grades. */
  const webOffsets = (el, r) => {
    const parent = el.parentElement;
    if (!parent || el === root || prevElement(el)) return {};
    const ps = getComputedStyle(parent), pr = parent.getBoundingClientRect(), px = (k) => (parseFloat(ps[k]) || 0) * scale;
    const left = pr.left + px("borderLeftWidth") + px("paddingLeft"), right = pr.right - px("borderRightWidth") - px("paddingRight");
    const top = pr.top + px("borderTopWidth") + px("paddingTop");
    const out = {}, lg = r.left - left, rg = right - r.right;
    if (!(lg > 1 && Math.abs(lg - rg) <= 1) && lg > 0.01) out.offsetLeft = lg / scale;
    if (r.top - top > 0.01) out.offsetTop = (r.top - top) / scale;
    return out;
  };
  const boxCheck = (el, r, rule, extra) => {
    if (measured.has(el)) return;
    measured.add(el);
    const offs = offsOf(web ? webOffsets(el, r)
      : { left: X(r.left), top: Y(r.top), width: r.width / scale, height: r.height / scale }, profile.base);
    if (Object.keys(offs).length) add({ rule, severity: sev(offs), element: describe(el), off: offs, ...(extra || {}) });
  };
  const within = (el, test) => { for (let n = el.parentElement; n && n !== root.parentElement; n = n.parentElement)
    if (test(n)) return n; return null; };
  const isMark = (n) => n.hasAttribute && n.hasAttribute("data-fnl-grid");
  const contentBox = (c) => { const s = getComputedStyle(c), r = c.getBoundingClientRect(), px = (k) => (parseFloat(s[k]) || 0) * scale;
    return { left: r.left + px("borderLeftWidth") + px("paddingLeft"), right: r.right - px("borderRightWidth") - px("paddingRight") }; };
  const SPACING = ["paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "marginTop", "marginRight",
    "marginBottom", "marginLeft", "rowGap", "columnGap"];
  const iconDone = new Set();
  for (const el of Array.from(root.querySelectorAll("*"))) {
    if (isMark(el) || within(el, isMark)) continue;
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (!visible(s, r)) continue;
    const tag = tagOf(el), small = r.width <= ICON && r.height <= ICON;
    const svg = within(el, (n) => tagOf(n) === "svg");
    if (svg) {
      const sr = svg.getBoundingClientRect();
      if (sr.width <= ICON && sr.height <= ICON) continue;
      const cls = el.getAttribute("class") || "";
      if (tag === "text") boxCheck(el, r, "grid-chart", { part: "text", uncertain: true });
      else if (tag === "rect" && /frame|panel|plot|background|\bbg\b/.test(cls)) boxCheck(el, r, "grid-chart", { part: "frame", uncertain: true });
      else if (/tick/.test(cls) && !within(el, (n) => /tick/.test(n.getAttribute("class") || ""))) {
        const vertical = r.height >= r.width, at = vertical ? X(r.left) : Y(r.top), d = grade(at, profile.base);
        const m = vertical && majors && majors.length ? majors.reduce((a, b) => (Math.abs(b - at) < Math.abs(a - at) ? b : a)) : null;
        const major = m === null ? undefined : { nearest: m, off: r2(Math.abs(at - m)) };
        if (d) add({ rule: "grid-chart", part: "tick", severity: d.subpixel ? "low" : "medium", element: describe(el),
          off: { [vertical ? "left" : "top"]: d }, major, uncertain: true });
      }
      continue;
    }
    if (iconDone.has(el)) continue;
    const kids = el.children ? Array.from(el.children) : [];
    const wrapsIcon = kids.length === 1 && ["svg", "img"].includes(tagOf(kids[0]))
      && !Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent.trim());
    if (small && (tag === "svg" || tag === "img" || wrapsIcon)) {
      if (wrapsIcon) iconDone.add(kids[0]);
      const offs = web ? offsOf({ width: r.width / scale, height: r.height / scale }, Math.min(profile.base, 4))
        : offsOf({ left: X(r.left), top: Y(r.top), width: r.width / scale, height: r.height / scale }, profile.base);
      for (const [k, v] of [["pixelLeft", r.left], ["pixelTop", r.top]]) if (Math.abs(v - Math.round(v)) > 0.01)
        offs[k] = { at: r2(v), nearest: Math.round(v), off: r2(Math.abs(v - Math.round(v))), subpixel: true };
      measured.add(el);
      if (Object.keys(offs).length) add({ rule: "grid-icon", severity: sev(offs), element: describe(el), off: offs });
      continue;
    }
    if (tag === "svg") { boxCheck(el, r, "grid-box", { part: "chart frame" }); continue; }
    if (s.display !== "inline") {
      const vals = {};
      for (const k of SPACING) { const v = String(s[k] || ""); if (/^-?[\d.]+px$/.test(v) && parseFloat(v) !== 0) vals[k] = Math.abs(parseFloat(v)); }
      if (web && vals.marginLeft && Math.abs(vals.marginLeft - (vals.marginRight || 0)) <= 1) { delete vals.marginLeft; delete vals.marginRight; }
      const offs = offsOf(vals, profile.base);
      for (const k of Object.keys(offs)) if (onScale(vals[k])) offs[k].onScale = true;
      if (Object.keys(offs).length) add({ rule: "grid-spacing", severity: sev(offs), element: describe(el), off: offs });
    }
    if (painted(s)) {
      boxCheck(el, r, "grid-box");
      if (boxes.length < LIMIT) boxes.push({ ...describe(el), left: r2(X(r.left)), top: r2(Y(r.top)),
        right: r2(X(r.right)), bottom: r2(Y(r.bottom)) });
      else capped = true;
    }
    const textNode = Array.from(el.childNodes).find((n) => n.nodeType === 3 && n.textContent.trim());
    if (!textNode) continue;
    const lh = String(s.lineHeight || "normal");
    const lhKey = /^[\d.]+px$/.test(lh) ? lh : "normal";
    if (lhKey === "normal" || grade(parseFloat(lh), profile.lineStep)) {
      const h = heights[lhKey] || (heights[lhKey] = { count: 0, elements: [] });
      h.count++;
      if (h.elements.length < 5) h.elements.push(describe(el));
    }
    const range = document.createRange();
    range.selectNodeContents(textNode);
    const lines = Array.from(range.getClientRects()).filter((q) => q.width > 0 && q.height > 0);
    if (!lines.length) continue;
    const first = lines[0], last = lines[lines.length - 1];
    if (ink.length < LIMIT) ink.push({ left: r2(X(Math.min(...lines.map((q) => q.left)))), top: r2(Y(first.top)),
      right: r2(X(Math.max(...lines.map((q) => q.right)))), bottom: r2(Y(last.bottom)) });
    const align = String(s.textAlign || "start"), rtl = s.direction === "rtl";
    let exempt = null, container = el;
    if (/^(center|right|end|-webkit-center|-webkit-right)$/.test(align) || (rtl && /^(start|justify)$/.test(align))) exempt = "css-aligned";
    else if (lines.length === 1) {
      let box = contentBox(container);
      while (first.left - box.left <= 1 && box.right - first.right <= 1 && container !== root && container.parentElement) {
        container = container.parentElement;
        box = contentBox(container);
      }
      const lg = first.left - box.left, rg = box.right - first.right;
      if (lg > 1 && Math.abs(lg - rg) <= 1) exempt = "layout-centred";
      else container = el;
    }
    if (exempt) { boxCheck(container, container.getBoundingClientRect(), "grid-box", { why: "container of " + exempt + " text" }); continue; }
    const at = X(first.left);
    if (texts.length < LIMIT) texts.push({ ...describe(el), left: r2(at), top: r2(Y(first.top)), bottom: r2(Y(last.bottom)), lines: lines.length });
    else capped = true;
    if (!majors || !majors.length) continue;
    const m = majors.reduce((a, b) => (Math.abs(b - at) < Math.abs(a - at) ? b : a)), off = Math.abs(at - m);
    if (off > 0.01) add({ rule: "grid-text-edge", severity: off <= 0.5 ? "low" : "medium", element: describe(el),
      off: { textLeft: { at: r2(at), nearest: m, off: r2(off), subpixel: off <= 0.5 } } });
  }
  for (const [value, h] of Object.entries(heights)) {
    if (value === "normal") add({ rule: "grid-line-height", severity: "medium", value, count: h.count, elements: h.elements,
      uncertain: true, note: "line-height normal resolves to about 1.2 times the font size, off the line step" });
    else { const d = grade(parseFloat(value), profile.lineStep);
      add({ rule: "grid-line-height", severity: d.subpixel ? "low" : "medium", value, nearest: d.nearest, count: h.count, elements: h.elements }); }
  }
  const de = document.documentElement;
  if (profile.container) {
    for (const el of Array.from(document.querySelectorAll(".container")).slice(0, 20)) {
      if (el.closest && el.closest("[data-fnl-grid]")) continue;
      const r = el.getBoundingClientRect(), w = r.width / scale;
      if (!(r.width > 0)) continue;
      const left = r.left - rr.left, right = rr.right - r.right, centred = Math.abs(left - right) <= scale;
      if (w > profile.container + 0.5 || (profile.framework !== "tailwind" && !centred))
        add({ rule: "grid-container", severity: "medium", element: describe(el), width: r2(w), expected: profile.container,
          centred, note: "the framework's container at this breakpoint" });
    }
  }
  return JSON.stringify({ snippet: "grid", ok: true,
    profile: { ...profile, majors, majorsSource },
    root: { left: r2(rr.left), top: r2(rr.top), width: r2(rr.width), height: r2(rr.height), scale: Math.round(scale * 10000) / 10000 },
    viewport: { width: de.clientWidth, height: de.clientHeight },
    scroll: { x: window.scrollX || 0, y: window.scrollY || 0 }, devicePixelRatio: window.devicePixelRatio || 1,
    counts, results, edges: { boxes, text: texts, ink }, capped, uncertain });
})()
