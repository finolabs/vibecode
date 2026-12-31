# Grid mode

Enforcer for every rule in this file: agent judgment (advisory), except where a script is named as the evidence. Grid findings never block a merge on their own.

The grid is measured, not guessed: an overlay on the real rendered page, `scripts/ui/grid.js` on the computed boxes, and `scripts/ui/grid_pixels.py` on the real screenshot. A vision model from another family judges the captures with those measurements, and the reviewer combines the readings into one verdict.

## When it runs

- Every slide, artifact or chart with a fixed canvas.
- A web change when the repository's design tokens declare a spacing base (8 px, or 4 px read as 4), or when the user asks for it.
- Beside **audit** (which reads the spacing scale) and **responsive** (which runs the grid check at each width it captures).

## Grid profile

One profile per captured width, set with one evaluation before the snippets run:

```js
globalThis.__fnlGrid = { root: ".slide", base: 8, margin: 64, lineStep: 8, majors: Array.from({ length: 19 }, (_, i) => 64 + 64 * i) }
```

| Surface | `base` | `lineStep` | `majors` | `margin` |
| --- | --- | --- | --- | --- |
| Fixed canvas (a 1280 by 720 slide) | 8 | 8 | every 64 px from the margin: 64, 128, ... 1216 | 64 |
| Web with grid tokens | the tokens' base (default 8) | 4 | `"columns"` (resolved from the root's computed `grid-template-columns`, gap, padding and `justify-content`), or the column starts as a list | the layout's margin |
| Web without grid tokens | the tokens' base (default 8) | 4 | `null`: no major lines, no text-edge check | 0 |
| Web on a known framework | the framework's step | 4 | the framework's column starts at that width, from `grid_profile.py` | the first column start |

When the repository uses Tailwind, Bootstrap, IBM Carbon or Atlassian tokens, `python3 -I scripts/ui/grid_profile.py --repo <checkout> --width <viewport>` prints the profile: it finds the framework (a `package.json` dependency, a Tailwind config or `@import "tailwindcss"`, a Bootstrap Sass import) and reads Tailwind `@theme` and Bootstrap Sass overrides. Assign its `profile` to `globalThis.__fnlGrid`. Use one profile per captured width. Two frameworks found: pass `--framework`. None found: set the profile by hand. What each framework contributes:

| Framework | `base` | Majors | Also checked |
| --- | --- | --- | --- |
| Bootstrap 5.3 | 4 | 12 columns inside the centred container (540 to 1320 px by breakpoint), text half a gutter in | `.container` width and centring |
| IBM Carbon | 8 | 4, 8 or 16 columns inside the margins, text 16 px in | Carbon's 2, 4 and 12 px steps are `low`, not `medium` |
| Tailwind 4 | 4 | none: the product's own grid tokens, or no text-edge check | `.container` width |
| Atlassian | 8 | none, as Tailwind | the 2, 4, 6, 12 and 20 px tokens are `low` |

`surface` is `canvas` or `web`. It defaults to `canvas` when `lineStep` is 8, else `web`; `grid_profile.py` sets `web`. The two surfaces measure different things:

- **Canvas:** every box's position and size is graded.
- **Web:** layout sizes are fluid, content-sized or centred, so `grid.js` grades:
  - spacing values: padding, gaps and margins, skipping equal side margins, which are auto centring;
  - a first child's offset from its parent's content edge, skipping a child centred in its parent;
  - icon sizes, on a 4 px step.

  It does not grade box sizes, later siblings' positions or full-bleed bands, and the analyser reports only the edges of elements `grid.js` still flags. Mark a region that is meant to sit off the grid, such as an embedded third-party widget or an illustration, with `data-fnl-grid="off"`: `grid.js` skips that element and everything inside it.

`root` is a selector for the slide element or the layout container. Resolve the profile again at each breakpoint, since columns change there. Without the global, both snippets use the document root, base 8, no majors, margin 0 and line step 4, and say so (`"source": "default"`); a fixed canvas measured without its profile is `unverified`.

## Steps

Keep every capture and output in a local folder outside the repository or in a git-ignored one; never commit or upload them.

1. **Set the profile** at the width under review: from `python3 -I scripts/ui/grid_profile.py --repo <checkout> --width <window.innerWidth> --layout-width <document.documentElement.clientWidth>` when the repository uses a known framework, else by hand. The window width picks the breakpoint. The layout width, the viewport less a scrollbar, centres the container.
2. **Grid on.** Run `scripts/ui/grid-overlay.js`. It adds one element with the attribute `data-fnl-grid` over the root and reports `on: true`; `on: false` with a reason means it could not draw. Capture the viewport, labelled as grid-on. A product's own overlay (a `g8` class) is reported and not used.
3. **Measure the code.** Run `scripts/ui/grid.js` and save its JSON to a file.
4. **Grid off.** Run `scripts/ui/grid-overlay.js` again (`removed: true`). Capture the viewport at the same scroll position: this is the grid-off capture the analyser reads and the delivery capture the verdict reads.
5. **Measure the pixels.** Run `python3 -I scripts/ui/grid_pixels.py --png <grid-off capture> --grid <grid.js output>`. For a native export with no HTML render (a slide deck exported to PNG), run it with `--profile <file>` instead: the profile above plus `canvasWidth` (and `origin`, `scale` when the canvas is not the whole image).
6. **Clearance.** Run `scripts/ui/clearance.js` (also part of responsive mode).
7. **Packet.** Run `python3 -I scripts/ui/grid_packet.py build --width <w> --overlay <grid-on capture> --plain <grid-off capture> --grid <grid.js output> --pixels <analyser output> [--profile <grid_profile.py output>] --out <new folder>`. It writes `packet-<w>.json`: both captures by path and hash, the measured findings numbered `M1` and up, the conversion to root pixels, and the brief and answer format for the vision model.
8. **Vision review.** Hand each packet, with its two captures, to the `ui-review` role (`route_pick.py pick --kind ui-review --level <1-5>`; `review_route.py` for a pull request's UI review) through `delegate`. Prefer a vision-strong model: Codex Terra or Antigravity Carbon (see `delegate`'s model notes). The model answers in the packet's format. When every other family is out of quota, judge the packet with the host model and say in the report that the opinion is same-family.
9. **Reconcile.** Run `python3 -I scripts/ui/grid_packet.py reconcile --packet <packet> --vision <answer> --author-family <family>`.
10. **Combine** as "One verdict" says, then check the lessons below by eye on the grid-on capture.

## What is measured

| Rule | Evidence | Reports |
| --- | --- | --- |
| `grid-box` | `grid.js` | On a canvas, a painted box (own background, border or shadow) or the container of exempt text; on the web, only a first child's offset from its parent's content edge. Either whose left, top, width or height is off the base |
| `grid-spacing` | `grid.js` | Padding, margin and gap values off the base; a value on the framework's scale is `low` and marked `onScale` |
| `grid-container` | `grid.js` | A `.container` wider than the framework's container at that breakpoint, or not centred (Bootstrap, Carbon) |
| `grid-line-height` | `grid.js` | Line-heights off the line step, grouped by value; `normal` is reported as uncertain |
| `grid-text-edge` | `grid.js` | Start-aligned text whose first line does not start on a major (only with majors). Text centred or right-aligned by CSS, or centred by layout within 1 px, is exempt; its container is measured instead |
| `grid-icon` | `grid.js` | Icon frames of 48 px or less off the base or off whole pixels; the glyph inside is free |
| `grid-chart` | `grid.js` | Chart frames, panels, text and tick positions on the base (ticks also against the majors); data marks are not measured |
| `pixel-edge` | `grid_pixels.py` | A painted box, fill, rule or divider edge in the screenshot off the base. Edges inside the text areas `grid.js` reports are glyphs and are dropped; an edge with a varying side (an image, letter bottoms) is `uncertain` |
| `pixel-text-edge` | `grid_pixels.py` | A text block (two or more lines starting at one column, with nothing painted to their left across the line) off the nearest major, or off the base without majors; up to 2 px right of it is a glyph's side bearing, not a finding |
| Clearance | `clearance.js` | An emphasis fill closer than 8 px to a rule, divider or neighbouring fill |

The analyser also cross-checks each pixel edge with the `grid.js` edges: `agree`, `disagree` (code and pixels give different grid results), `pixels-only` (painted, but no code edge explains it) and a `code-only` count (a painted box the capture does not show).

## One verdict from code, pixels and the reviewer

Each grid finding names its evidence: `code+pixels`, `code`, `pixels`, `vision` (with `+vision` when the model agrees with a measurement) or `eye`. The measurements are the evidence; the vision model adds what they cannot see.

- `reconcile` marks each vision finding:
  - `agree` when it names or overlaps a measured finding;
  - `disagree` when it contradicts a measurement: it says so about a finding, or it claims misalignment over a box the code measured on the grid. A `disagree` is reported as uncertain, never dropped. Open it zoomed and decide, as for the analyser's `disagree`.
  - `vision-only` for what no measurement covers: an image, an illustration, optical alignment, balance. Report it with evidence `vision`.
- A measured finding the model did not mention stays as measured.

- Report a finding both scripts agree on as found.
- Open every `disagree` and `pixels-only` item zoomed on the grid-on capture, decide which reading the render supports and say why. The pixels are what the user sees: for a transformed, scaled or sub-pixel element they win.
- A `code` finding the pixels cannot see (single-line text, an edge softer than the threshold) or a `pixels` finding the code does not explain is checked by eye before it is reported, or reported as unverified.
- An `uncertain` reading (`line-height: normal`, a chart part, a text edge no code confirms, a `space-*` column distribution) is confirmed by eye.

## Severity and disposition

- Off-grid positions, sizes, gaps, line-heights and text edges: `medium`. Within 0.5 px (code) or 1 px (pixels): `subpixel`, `low`.
- Clearance: `medium` for a gap above 0. A gap of 0 is `high` only when it is a real overlap, where the fill crosses a rule or another fill, as responsive mode gives it. A gap of 0 marked `boundary` is `uncertain` and confirmed by eye: the rule runs along the fill's whole edge, outside it.
- Nothing else in grid mode is `blocking`. Grid findings go under `### Deferrable`, so they never make the verdict `REWORK` on their own. A defect a grid capture happens to show that blocks on its own terms (clipped text, overlap, broken layout) keeps its own disposition.

## Lessons a grid shows

| # | Rule |
| --- | --- |
| 1 | Where the profile has majors, start-aligned text starts on a major; a filled or bordered box hangs its padding outside the text, so the text edge, not the box edge, aligns (`grid.js` and the analyser measure the text edge; the padding is judged by eye). |
| 2 | When a footer or source line runs across a full-height panel, move the footer beside the panel, on the same grid; never cut the panel short. |
| 3 | On a fixed canvas, the main content block does not start within one major row (64 px) below the head, and the free space above and below it is roughly even. |
| 4 | A title in a column beside the content aligns its top with the top of the first content box. |
| 5 | On slides, in bentos and lanes: 16 px between boxes, 32 px padding (24 px in small tiles), at least 8 px between two text lines in one tile; the text sits on a major. |
| 6 | Data marks follow the data; choose the axis scale so ticks land on the base or a major (for example, 100 units = 192 px). |

Airy web defaults for story pages only (owner guidance, design judgment): body 14/24, 16/28, 18/32; headings 30/36, 48/56; 64 to 96 px between sections.

## Grid pass and receipt

The receipt line gains `grid=<value>`:

- `on`: the overlay, `grid.js` and the analyser all ran on the resolved profile.
- `pixels-only`: a native export or a non-HTML artifact, read by the analyser alone.
- `unverified`, with the reason and which readings ran: a grid check applies but one of them could not run.
- `n/a`, with the reason: no capture exists, or the surface has no fixed canvas and no declared grid.

None of these blocks. Grid mode waives no other check: a web run with no browser is still **BLOCKED** for the other web checks (`review.md` step 4).

## The grid on, then off

Design and review with the grid on; the owner's final look is with it off. Grid findings come from the grid-on capture and the two outputs; the verdict and the anti-slop read come from the grid-off captures. During design, show the owner one component at a time with the grid on; the finished set goes once with the grid off. Never ship a deliverable with the overlay on.

## Grid tool reference

Four grid tools sit apart from the read-only snippets:

| Tool | What it does |
| --- | --- |
| `scripts/ui/grid-overlay.js` | Draws the grid profile over the grid root, and takes it off on the next run. The one snippet that changes the DOM, by a narrow exception: it adds and removes one element carrying `data-fnl-grid` in the review tab, and nothing else |
| `scripts/ui/grid_pixels.py` | Run with `python3 -I`, on a local PNG capture with the grid off: finds the painted edges, rules and text-block edges with the Python standard library only, measures them against the profile, and cross-checks them with the saved `grid.js` output. Reads its inputs only: no network, no write, bounded image size, JSON out |
| `scripts/ui/grid_profile.py` | Run with `python3 -I` on the checkout: finds Tailwind, Bootstrap, IBM Carbon or Atlassian tokens and prints the grid profile for one width (base, scale, columns, container, majors). Reads only, never follows a symbolic link, skips dependency folders, bounded, no network |
| `scripts/ui/grid_packet.py` | Run with `python3 -I`: `build` writes one packet per width for a vision model (both captures by path and hash, the measured findings, the brief and the answer format) into a new folder; `reconcile` merges the model's answer with the measurements (`agree`, `disagree` kept as uncertain, `vision-only`, `measured-only`). Calls no model, no network |
