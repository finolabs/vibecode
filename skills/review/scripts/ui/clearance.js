/* ui-review-gate clearance snippet. One expression: pass the whole file to the host's page-evaluation tool.
   Read-only: no network, no storage, no navigation, no DOM change. Returns a JSON string.
   Measures how far each emphasis fill (an element whose own background colour differs from what is behind it:
   a highlight, tile, badge or emphasised row) stays from the rules and dividers around it (visible border
   sides, <hr>, thin filled bars) and from neighbouring fills. A gap under MIN px on a facing side is reported;
   a gap of 0 means the fill touches or crosses the rule. Rounded corners, transforms and background images make
   a reading uncertain, and such pairs say so. */
(() => {
  const MIN = 8, LIMIT = 50, MAX_FILLS = 200, MAX_RULES = 400, THIN = 3;
  const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
  const alpha = (c) => { const m = /rgba?\(([^)]+)\)/.exec(c || ""); if (!m) return 0;
    const p = m[1].split(/[ ,/]+/).filter(Boolean); return p.length > 3 ? parseFloat(p[3]) : 1; };
  const visible = (s, r) => s.display !== "none" && s.visibility !== "hidden" && parseFloat(s.opacity) > 0
    && r.width > 0 && r.height > 0;
  const behind = (el) => { for (let n = el.parentElement; n; n = n.parentElement) {
      const c = getComputedStyle(n).backgroundColor; if (alpha(c) > 0) return c; } return "rgb(255, 255, 255)"; };
  const describe = (el) => ({ tag: el.tagName.toLowerCase(), id: el.getAttribute("id") || null,
    class: (el.getAttribute("class") || "").slice(0, 60) || null });
  const box = (r) => ({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
  const SIDES = [["top", "Top"], ["bottom", "Bottom"], ["left", "Left"], ["right", "Right"]];
  const fills = [], rules = [];
  for (const el of Array.from(document.querySelectorAll("body *"))) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (!visible(s, r)) continue;
    const odd = s.transform !== "none" || parseFloat(s.borderRadius) > 0 || s.backgroundImage !== "none";
    const own = s.backgroundColor;
    const thin = r.height <= THIN || r.width <= THIN;
    if (el.tagName === "HR" || (thin && (alpha(own) > 0 || s.backgroundImage !== "none"))) {
      if (rules.length < MAX_RULES) rules.push({ el, b: box(r), side: "divider", odd });
      continue;
    }
    for (const [side, Side] of SIDES) {
      const t = parseFloat(s[`border${Side}Width`]);
      if (!(t > 0) || s[`border${Side}Style`] === "none" || alpha(s[`border${Side}Color`]) === 0) continue;
      const b = box(r);
      if (side === "top") b.bottom = r.top + t; else if (side === "bottom") b.top = r.bottom - t;
      else if (side === "left") b.right = r.left + t; else b.left = r.right - t;
      if (rules.length < MAX_RULES) rules.push({ el, b, side, odd });
    }
    const big = r.width * r.height > 0.6 * vw * vh;
    if (!big && alpha(own) > 0 && own !== behind(el) && fills.length < MAX_FILLS) fills.push({ el, b: box(r), odd });
  }
  const gap = (a, b) => {
    const dx = Math.max(0, b.left - a.right, a.left - b.right), dy = Math.max(0, b.top - a.bottom, a.top - b.bottom);
    if (dx > 0 && dy > 0) return null;
    return Math.round(Math.max(dx, dy) * 10) / 10;
  };
  const findings = [];
  let checked = 0;
  fills.forEach((f, i) => {
    for (const r of rules) {
      if (f.el === r.el || f.el.contains(r.el)) continue;
      const g = gap(f.b, r.b); checked++;
      if (g === null || g >= MIN || findings.length >= LIMIT) continue;
      /* A rule exactly as long as the fill's edge, touching it from outside, is the fill's own boundary (a band under a
         nav's bottom border, a selected row between its row dividers): reported as uncertain, never as an overlap. */
      const a = f.b, b = r.b, horizontal = b.bottom - b.top <= b.right - b.left;
      const spans = horizontal ? Math.abs(b.left - a.left) <= 1 && Math.abs(b.right - a.right) <= 1
        : Math.abs(b.top - a.top) <= 1 && Math.abs(b.bottom - a.bottom) <= 1;
      const outside = horizontal ? b.bottom <= a.top + 0.5 || b.top >= a.bottom - 0.5 : b.right <= a.left + 0.5 || b.left >= a.right - 0.5;
      const boundary = g === 0 && spans && outside;
      findings.push({ fill: describe(f.el), against: "rule", rule: { ...describe(r.el), side: r.side }, gap: g,
        ...(boundary ? { boundary: true } : {}), uncertain: boundary || f.odd || r.odd });
    }
    for (const o of fills.slice(i + 1)) {
      if (f.el.contains(o.el) || o.el.contains(f.el)) continue;
      const g = gap(f.b, o.b); checked++;
      if (g === null || g >= MIN || findings.length >= LIMIT) continue;
      findings.push({ fill: describe(f.el), against: "fill", other: describe(o.el), gap: g, uncertain: true });
    }
  });
  return JSON.stringify({ snippet: "clearance", min: MIN, viewport: { width: vw, height: vh },
    fills: fills.length, rules: rules.length, pairsChecked: checked, findings,
    capped: fills.length >= MAX_FILLS || rules.length >= MAX_RULES || findings.length >= LIMIT });
})()
