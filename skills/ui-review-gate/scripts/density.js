/* ui-review-gate density snippet. One expression: pass the whole file to the host's page-evaluation tool.
   Read-only: no network, no storage, no navigation, no DOM change. Returns a JSON string.
   Counts what the viewport shows now: controls (disabled ones too), filled controls, names that controls share, pills
   and the table or list rows that carry one, icons, words, repeated texts, and bordered or filled boxes. Hidden, fully
   clipped and off-screen elements are left out. Names and samples use only text that shows in full, or an explicit
   aria-label, title or placeholder; text cut by an edge counts by its shown part in "words" and nowhere else. It gives
   counts and samples, never a verdict; the sizes below only recognise a pill or an icon.
   It cannot see inside canvas, images, frames or shadow roots ("unseen" counts them), field values, or what covers an
   element, and it cannot tell whether a word, a mark or a control is needed. */
(() => {
  const SAMPLES = 5, LISTS = 20, PILL = { height: 32, chars: 30, radius: 3 }, ICON = 48, KEEP = 200;
  const ROLES = /^(button|link|checkbox|radio|switch|tab|menuitem|menuitemcheckbox|menuitemradio|option|slider|spinbutton|combobox|textbox|searchbox)$/;
  const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
  const tagOf = (el) => el.tagName.toLowerCase();
  const clean = (t) => (t || "").replace(/\s+/g, " ").trim();
  const clear = (c) => !c || /^transparent$|^rgba\(.*, ?0(\.0+)?\)$|\/ ?0(\.0+)?\)$/.test(c);
  const cut = (r, c) => ({ left: Math.max(r.left, c.left), top: Math.max(r.top, c.top),
    right: Math.min(r.right, c.right), bottom: Math.min(r.bottom, c.bottom) });
  const shows = (b) => b.right - b.left > 1 && b.bottom - b.top > 1; /* a 1 px box is screen-reader text or a rule */
  const seen = new Map();
  /* Style, visibility and the clip an element passes to its children; ancestors are worked out once. */
  const info = (el) => {
    if (seen.has(el)) return seen.get(el);
    const s = getComputedStyle(el), tag = tagOf(el), up = el.parentElement ? info(el.parentElement) : null;
    const r = el.getBoundingClientRect(), page = { left: 0, top: 0, right: vw, bottom: vh };
    const boxless = s.display === "contents"; /* its children show, but it has no box to clip, fade or hold them */
    const gone = Boolean(up && up.gone) || s.display === "none"
      || (!boxless && (parseFloat(s.opacity) === 0 || Boolean(el.checkVisibility && !el.checkVisibility())));
    /* A fixed box escapes every clip below an ancestor that holds fixed boxes; an absolute one also stops at a positioned one. */
    const holds = !boxless && ([s.transform, s.perspective, s.filter, s.backdropFilter].some((v) => v && v !== "none")
      || /paint|layout|strict|content/.test(s.contain || ""));
    let from = up;
    if (s.position === "fixed") while (from && !from.holds) from = from.up;
    if (s.position === "absolute") while (from && !from.holds && (from.boxless || from.s.position === "static")) from = from.up;
    const clip = from ? from.inner : page;
    const clips = s.overflow !== "visible" && !boxless && s.display !== "inline" && !/^(html|body)$/.test(tag);
    const it = { el, tag, s, r, up, gone, boxless, holds, clip, inner: clips ? cut(r, clip) : clip, shown: "" };
    it.visible = !gone && s.visibility === "visible" && shows(cut(r, clip));
    seen.set(el, it);
    return it;
  };
  /* The one reading of text: each text node on screen, measured against its clip, in page order. Text that shows in full
     joins "shown" of its parent and every ancestor, up to KEEP characters; names, samples and pills read only that. */
  const written = [];
  const read = (it) => {
    if (it.gone || it.s.contentVisibility === "hidden" || /^(textarea|select|script|style|noscript|template)$/.test(it.tag)) return;
    /* A closed details paints its first summary only; the browser still lays out the rest. */
    const closed = it.tag === "details" && !it.el.hasAttribute("open");
    const summary = closed && Array.from(it.el.children).find((c) => tagOf(c) === "summary");
    for (const child of Array.from(it.el.childNodes)) {
      if (closed && child !== summary) continue;
      if (child.nodeType === 1) read(info(child));
      if (child.nodeType !== 3 || it.s.visibility !== "visible") continue;
      const text = child.textContent.replace(/\s+/g, " ");
      let whole = 0, part = 0, full = true;
      if (clean(text)) {
        const range = document.createRange();
        range.selectNodeContents(child);
        for (const line of Array.from(range.getClientRects())) {
          if (!line.width) continue;
          const b = cut(line, it.inner), width = shows(b) ? b.right - b.left : 0;
          whole += line.width;
          part += width;
          full = full && width > line.width - 1 && (b.bottom - b.top) * 2 >= line.height;
        }
        if (!part) continue;
        written.push({ it, text: clean(text), share: part / whole, full });
      }
      if (full) for (let n = it; n && n.shown.length < KEEP; n = n.up) n.shown = (n.shown + text).slice(0, KEEP);
    }
  };
  read(info(document.body));
  const above = (it, test) => { for (let n = it.up; n; n = n.up) if (test(n)) return n; return null; };
  const isControl = ({ el, tag, s }) => {
    if (tag === "a") return el.hasAttribute("href");
    if (tag === "input") return (el.getAttribute("type") || "").toLowerCase() !== "hidden";
    if (/^(button|select|textarea|summary)$/.test(tag) || ROLES.test(el.getAttribute("role") || "")) return true;
    return parseInt(el.getAttribute("tabindex"), 10) >= 0 && !/auto|scroll/.test(s.overflow); /* not a scroll region */
  };
  const nameOf = ({ el, tag, shown }) => clean(el.getAttribute("aria-label")
    || (/^(input|select|textarea)$/.test(tag) ? el.labels && el.labels[0] && info(el.labels[0]).shown : shown)
    || el.getAttribute("title") || el.getAttribute("placeholder"));
  const filled = ({ s, up }) => {
    if (s.backgroundImage !== "none") return true;
    let n = up;
    while (n && clear(n.s.backgroundColor)) n = n.up;
    return !clear(s.backgroundColor) && s.backgroundColor !== (n ? n.s.backgroundColor : "rgb(255, 255, 255)");
  };
  const bordered = ({ s }) => ["Top", "Right", "Bottom", "Left"].every((side) => parseFloat(s[`border${side}Width`]) > 0
    && !/^(none|hidden)$/.test(s[`border${side}Style`]) && !clear(s[`border${side}Color`]));
  const ICON_CLASS = /(^|\s)(icon|icons|fa|fas|far|bi|material-icons|material-symbols)(-|\s|$)/i;
  const isIcon = ({ el, tag, r }) => Math.max(r.right - r.left, r.bottom - r.top) <= ICON
    && (/^(svg|img)$/.test(tag) || (!el.children.length && ICON_CLASS.test(el.getAttribute("class") || "")));
  const isPill = (it) => {
    const h = it.r.bottom - it.r.top, length = clean(it.shown).length;
    const radius = parseFloat(it.s.borderRadius) * (/^[\d.]+%/.test(it.s.borderRadius) ? h / 100 : 1);
    return h <= PILL.height && length > 0 && length <= PILL.chars && radius >= PILL.radius && (filled(it) || bordered(it));
  };
  const isList = ({ el, tag }) => /^(table|ul|ol)$/.test(tag) || /^(table|grid|treegrid|list|listbox)$/.test(el.getAttribute("role") || "");
  const isHead = (c) => (tagOf(c) === "th" && c.getAttribute("scope") !== "row") || c.getAttribute("role") === "columnheader";
  const isRow = ({ el, tag }) => (/^(tr|li)$/.test(tag) || /^(row|listitem|option)$/.test(el.getAttribute("role") || ""))
    && !(el.children.length && Array.from(el.children).every(isHead));
  const all = Array.from(document.querySelectorAll("body *")).map(info).filter((it) => it.visible);
  const controls = new Set(all.filter(isControl)), icons = new Set(), pills = new Set(), boxes = [], unseen = [];
  const lists = new Map(), listed = new Set(), names = new Map(), texts = new Map();
  const add = (map, key) => { if (key) map.set(key, (map.get(key) || 0) + 1); };
  let words = 0;
  for (const it of all) {
    if (/^(canvas|img|video|iframe|object|embed)$/.test(it.tag) || it.el.shadowRoot) unseen.push(it);
    const drawn = above(it, (n) => icons.has(n) || n.tag === "svg"); /* part of an icon or drawing: only its text counts */
    if (controls.has(it)) add(names, nameOf(it).toLowerCase());
    else if (!drawn && isIcon(it)) icons.add(it);
    else if (!drawn && !above(it, (n) => pills.has(n)) && isPill(it)) pills.add(it);
    else if (!drawn && !/^(tr|td|th|thead|tbody|tfoot)$/.test(it.tag) && clean(it.shown)) {
      const b = cut(it.r, it.clip), shell = (b.right - b.left) * (b.bottom - b.top) > 0.6 * vw * vh;
      if (bordered(it) || (!shell && filled(it))) boxes.push(it);
    }
    const list = isRow(it) && above(it, isList);
    if (!list) continue;
    if (!lists.has(list)) lists.set(list, []);
    lists.get(list).push(it);
    listed.add(it);
  }
  for (const { it, text, share, full } of written) {
    const count = text.split(" ").filter((w) => /[\p{L}\p{N}]/u.test(w)).length;
    if (!count || icons.has(it) || above(it, (n) => icons.has(n))) continue;
    words += Math.max(1, Math.round(count * share)); /* text cut by an edge counts by the part that shows */
    if (full) add(texts, text.toLowerCase());
  }
  const sample = (it) => ({ tag: it.tag, id: it.el.getAttribute("id") || null, text: nameOf(it).slice(0, 40) || null });
  const group = (items, note) => ({ count: items.length, samples: items.slice(0, SAMPLES).map(sample),
    truncated: items.length > SAMPLES, ...(note ? { uncertain: true, note } : {}) });
  const repeats = (map, key, note) => {
    const found = [...map].filter(([, n]) => n > 1).sort((a, b) => b[1] - a[1]);
    return { count: found.length, samples: found.slice(0, LISTS).map(([t, count]) => ({ [key]: t.slice(0, 40), count })),
      truncated: found.length > LISTS, uncertain: true, note };
  };
  const marked = new Set([...pills].map((p) => (listed.has(p) ? p : above(p, (n) => listed.has(n))))); /* nearest row only */
  const rows = [...lists].map(([list, members]) => ({ ...sample(list), rows: members.length,
    rowsWithPill: members.filter((row) => marked.has(row)).length })).sort((a, b) => b.rowsWithPill - a.rowsWithPill);
  const inControl = (it) => Boolean(above(it, (n) => controls.has(n)));
  const isButton = (it) => !/^(select|textarea)$/.test(it.tag)
    && (it.tag !== "input" || /^(submit|button|reset|image)$/i.test(it.el.getAttribute("type") || ""));
  return JSON.stringify({ snippet: "density", viewport: { width: vw, height: vh },
    controls: group([...controls], "an element made clickable by script alone is not seen"),
    filledControls: group([...controls].filter((it) => isButton(it) && filled(it)), "any fill unlike the one behind it"),
    sharedNames: repeats(names, "name", "an approximate accessible name"),
    pills: group([...pills], "recognised by paint, rounding and size: an avatar or a tag can look the same"),
    lists: { count: rows.length, samples: rows.slice(0, LISTS), truncated: rows.length > LISTS, uncertain: true,
      note: "only real tables and lists, or their roles: rows built from plain blocks are not seen" },
    icons: { inControl: group([...icons].filter(inControl), "small svg, img or icon-font elements"),
      outside: group([...icons].filter((it) => !inControl(it)), "small svg, img or icon-font elements") },
    words: { count: words, uncertain: true, note: "split at spaces; field values are not read" },
    repeatedTexts: repeats(texts, "text", "the same letters, not always the same meaning"),
    boxes: group(boxes, "a border on four sides, or a fill unlike the one behind it"),
    unseen: group(unseen) });
})()
