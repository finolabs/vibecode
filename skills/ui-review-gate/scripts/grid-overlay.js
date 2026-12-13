/* ui-review-gate grid overlay. One expression: pass the whole file to the host's page-evaluation tool; run it again
   to take the grid off. Returns a JSON string.
   Not read-only, by a narrow exception (owner decision Q3, 09/12/2026): it adds one element carrying the attribute
   data-fnl-grid to the review tab's DOM, and its next run removes that element. Nothing else changes: no source file,
   no storage, no network, no navigation, no other element.
   Draws the grid of the profile in the optional global __fnlGrid = { root, base, majors, margin, lineStep } (see
   references/grid.md) over the grid root: fine lines every base px, a line at each major, a stronger line at each
   content margin, all scaled with the root. Without the global: the document root, base 8, no majors, margin 0.
   A product's own overlay (a g8 class on <html>) is reported, never used. */
(() => {
  const MARK = "data-fnl-grid";
  const out = (o) => JSON.stringify({ snippet: "grid-overlay", ...o });
  if (typeof document === "undefined" || !document.documentElement || typeof document.createElement !== "function")
    return out({ on: false, reason: "not an HTML page" });
  const old = document.querySelector("[" + MARK + "]");
  if (old) { old.remove(); return out({ on: false, removed: true }); }
  const g = globalThis.__fnlGrid, given = !!g && typeof g === "object";
  const pos = (v, d) => (typeof v === "number" && isFinite(v) && v > 0 ? v : d);
  const base = pos(given && g.base, 8);
  const margin = given && typeof g.margin === "number" && isFinite(g.margin) && g.margin >= 0 ? g.margin : 0;
  const selector = given && typeof g.root === "string" ? g.root : null;
  let root = null;
  try { root = selector ? document.querySelector(selector) : document.documentElement; } catch (e) { root = null; }
  if (!root) return out({ on: false, reason: "no element matches the grid root", root: selector });
  const rr = root.getBoundingClientRect();
  if (!(rr.width > 0 && rr.height > 0)) return out({ on: false, reason: "the grid root has no box", root: selector });
  const scale = root.offsetWidth > 0 ? rr.width / root.offsetWidth : 1;
  let majors = [], uncertain = false;
  const raw = given ? g.majors : null;
  if (Array.isArray(raw)) majors = raw.filter((n) => typeof n === "number" && isFinite(n)).slice(0, 200);
  else if (raw === "columns") {
    const s = getComputedStyle(root);
    const tracks = String(s.gridTemplateColumns || "").split(/\s+/).map(parseFloat).filter((n) => isFinite(n));
    const px = (k) => parseFloat(s[k]) || 0;
    const gap = px("columnGap"), start = px("borderLeftWidth") + px("paddingLeft");
    const inner = root.offsetWidth - start - px("borderRightWidth") - px("paddingRight");
    const free = Math.max(0, inner - tracks.reduce((a, b) => a + b, 0) - gap * Math.max(0, tracks.length - 1));
    const jc = String(s.justifyContent || "normal");
    let x = start + (/center/.test(jc) ? free / 2 : /(^|\s)(end|flex-end|right)$/.test(jc) ? free : 0);
    if (/space-/.test(jc) || !tracks.length) uncertain = true;
    for (const t of tracks.slice(0, 200)) { majors.push(Math.round(x * 100) / 100); x += t + gap; }
  }
  const FINE = "rgba(0, 112, 243, 0.22)", MAJOR = "rgba(232, 0, 118, 0.45)", EDGE = "rgba(232, 0, 118, 0.85)";
  const at = (dir, p, colour) => `linear-gradient(${dir}, transparent ${p}px, ${colour} ${p}px, ${colour} ${p + 1}px, transparent ${p + 1}px)`;
  const layers = [];
  if (margin > 0) {
    const m = margin * scale;
    layers.push(at("to right", m, EDGE), at("to right", rr.width - m - 1, EDGE), at("to bottom", m, EDGE), at("to bottom", rr.height - m - 1, EDGE));
  }
  for (const m of majors) layers.push(at("to right", m * scale, MAJOR));
  const step = base * scale;
  layers.push(`repeating-linear-gradient(to right, ${FINE} 0 1px, transparent 1px ${step}px)`,
    `repeating-linear-gradient(to bottom, ${FINE} 0 1px, transparent 1px ${step}px)`);
  const left = rr.left + (window.scrollX || 0), top = rr.top + (window.scrollY || 0);
  const el = document.createElement("div");
  el.setAttribute(MARK, "on");
  el.setAttribute("aria-hidden", "true");
  el.setAttribute("style", `position:absolute;left:${left}px;top:${top}px;width:${rr.width}px;height:${rr.height}px;`
    + "margin:0;padding:0;border:0;pointer-events:none;z-index:2147483647;background-image:" + layers.join(","));
  document.documentElement.appendChild(el);
  const product = /(^|\s)g8(\s|$)/.test(document.documentElement.getAttribute("class") || "");
  return out({ on: true, root: selector || "html", base, scale: Math.round(scale * 10000) / 10000, margin,
    majors: majors.length, profile: given ? "global" : "default", uncertain,
    productOverlay: product ? "a g8 class is present on <html>; not used, this overlay shows the resolved profile" : null });
})()
