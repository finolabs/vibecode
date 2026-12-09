# UI review grid: an 8 px grid for design and review

Status: draft; spec only (no code); owner direction 09/12/2026; Q1 to Q8 settled by the owner on 09/12/2026.

## Why

Owner direction, 09/12/2026: a set of slide mocks looked unbalanced, and nobody could say why. The cause was that positions, gaps and line-heights sat off any grid. A pilot fixed it by snapping every value to a multiple of 8 and by working with a visible grid overlay while designing and reviewing. The owner approved each fixed component by eye with the grid on.

A second owner direction the same day refined the rule. Sizes and gaps on 8 px were not enough. Text must also start on a major column (64 px), and a box hangs its padding outside its text, so the text is what aligns, not the box edge.

`ui-review-gate` today measures contrast, target size, overflow and forms. Audit mode and the anti-slop criteria already ask the reviewer to look for inconsistent and uneven alignment, but only by eye: there is no overlay to see a grid and no measurement to find what sits off it, so a reviewer can pass a screen that the owner then rejects as unbalanced. This spec adds that: an overlay to see the grid, a snippet to measure it, a grid mode with its rules, and six review lessons from the pilot.

## Owner direction (09/12/2026)

| Direction | Source |
| --- | --- |
| Every position, size, gap and line-height sits on an 8 px grid. | Owner, 09/12/2026 |
| Design and UI review both work with a visible grid overlay; it comes off only for the owner's final look at the finished version. | Owner, 09/12/2026 |
| Text starts on a major column (every 64 px); a box hangs its padding (16 px) outside its text. | Owner, 09/12/2026 |
| Six review lessons (below, "Review lessons") become candidate rules. | Owner, 09/12/2026 |

The decisions below settle how they ship.

## Settled decisions (owner, 09/12/2026)

Relayed by the coordinating session from the owner's chat, 09/12/2026.

| # | Decision | Date |
| --- | --- | --- |
| Q1 | Web line-heights use a 4 px step, with airy defaults: body 14/24, 16/28 and 18/32 (about 1.7 to 1.75); headings tight at 1.1 to 1.25 (30/36, 48/56). Spacing stays on multiples of 8 by default (a repository's declared token base overrides it, Q4), with 64 to 96 px between sections as design guidance. Slides and other fixed canvases keep line-heights on multiples of 8. Why: the owner wants an airy design; spacing and the body ratio make a page airy, not the grid step, and an 8-only rule forces jumps (14/16 is too tight, 30/40 makes headings loose). | 09/12/2026 |
| Q2 | Major columns on responsive web come from the product's own grid tokens; without such tokens, the major-column check is skipped and only the fine grid is measured. | 09/12/2026 |
| Q3 | The overlay snippet may add and remove one `data-fnl-grid` element in the review tab, as a narrow exception to "no change to the DOM", listed apart from the read-only snippets and covered by its own test. | 09/12/2026 |
| Q4 | The grid base comes from the repository's design tokens (4 when they declare 4); the default is 8. | 09/12/2026 |
| Q5 | Grid findings are `medium` at most, so grid mode never blocks a merge by itself. | 09/12/2026 |
| Q6 | Grid mode runs automatically on slides, artifacts and charts with a fixed canvas; on web, only when the tokens declare a base or the user asks. | 09/12/2026 |
| Q7 | During design the owner sees one component at a time with the grid on; the finished set goes once with the grid off. | 09/12/2026 |
| Q8 | All six lessons go into `ui-review-gate` as advisory rules; only the text-edge check is measured by a script. | 09/12/2026 |


## Research: what the published systems say

Read 09/12/2026 through plain HTTP and the shared headless browser.

| Source | What it says that matters here |
| --- | --- |
| [Material Design 2, Spacing methods][m2-spacing] | All components align to an 8dp square baseline grid. Icons, type and some elements inside components can align to a 4dp grid. Type aligns to a 4dp baseline grid. Type may sit off the 4dp grid when it is centred within a component, such as a button or list item. Keylines are measured in increments of 8dp. |
| [Material Design 2, System icons][m2-icons] | System icons are 24 by 24dp (20dp dense), with a 20dp live area and 2dp of padding. Strokes are 2dp. Icons are placed on whole-pixel coordinates. |
| [Material Design 2, Responsive layout grid][m2-grid] | At 1240 to 1439dp: 12 columns, 200dp margins, scaling body. At 0 to 599dp: 16dp margins. Gutters and margins are fixed per breakpoint and may differ from each other. |
| [spec.fm, The 8-Point Grid][specfm] | Use multiples of 8 for the dimensions, padding and margin of block and inline elements. The author pairs the 8pt UI grid with a 4pt baseline grid for type, because line-heights do not always fit the 8 grid. Hard grid (snap containers) versus soft grid (measure 8pt between elements). Frame icons in a fixed box so their measurements stay consistent. Borders usually do not count toward spacing in design tools. |
| [IBM Carbon, 2x Grid][carbon-2x] | The mini unit is an 8 px square; columns, rows, boxes, margins and padding are multiples of it. Padding is 16 px at all standard breakpoints. "Always align type to the edge of box padding": type sits against the padding, never on it. At 1056 px: 16 columns of 64 px with 16 px margins. |
| [IBM Carbon, Spacing][carbon-spacing] | The spacing scale uses multiples of 2, 4 and 8: small steps for detail, large ones for layout density. |
| [Atlassian, Spacing][atl-spacing] | An 8 px base unit; the space tokens run from 0 to 80 px and are named by their percentage of the base, so the scale includes fractional steps such as 4 px (`space.050`) and 12 px (`space.150`) for compact and medium UI. Optical adjustment may deviate from the scale to balance visual weight, still in scale units. |
| [Apple HIG, Layout][apple-layout] | No 8 pt grid. Apple asks for alignment, consistent spacing, system margins, layout guides and safe areas; its platform metrics are given per platform rather than derived from a base unit. |
| [Tailwind CSS, Theme variables][tw-theme] and [Font size][tw-font] | The default spacing unit is `--spacing: 0.25rem` (4 px), and padding, margin and line-height utilities are multiples of it. The default type scale pairs sizes with 4 px line-height steps: `text-sm` 0.875rem / 1.25rem (14/20 px), `text-base` 1rem / 1.5rem (16/24), `text-lg` 1.125rem / 1.75rem (18/28), `text-3xl` 1.875rem / 2.25rem (30/36). |
| [Figma, Layout guides][figma-grid] | Uniform, column and row guides with margin, gutter and offset. Guides can be hidden without removing them, all at once with Shift+G, and they keep working while hidden. Design review toggles the grid on and off rather than deleting it. |

### Four design points: what the sources say and what was decided

1. **Line-height: on 8 or on a 4 baseline?** Material ("Type aligns to the 4dp baseline grid") and spec.fm (an 8pt UI grid with a 4pt baseline grid) set a 4 baseline for type. Carbon's spacing scale and Tailwind's default line-heights (20, 24, 28, 36 px on a 4 px spacing unit) show 4 px steps in use, though neither defines a type baseline by itself. Boxes, positions and gaps stay on 8. Decided by the owner (Q1, 09/12/2026), by surface:
   - **Fixed canvas** (slides, fixed-size artifacts and charts): line-heights on 8 (24, 32, 48), as the pilot did. A 20 px line-height on a fixed canvas is off-grid, `medium`.
   - **Web**: line-heights on a 4 px step, whatever the spacing base (20, 28, 36 are on the grid; 22 is not). Spacing stays on the base.

   The owner's airy web defaults (body 14/24, 16/28, 18/32; headings 30/36, 48/56; 64 to 96 px between sections) are design guidance that grid mode states and the reviewer applies by judgment (advisory); `grid.js` measures only the step.
2. **Icons and borders.** Icons follow Material and spec.fm: the icon's frame is on the grid (16, 24, 32 px) and sits on whole pixels; the glyph inside the frame (live area, 2 px stroke, optical corrections) is free. Borders: a border inside a `border-box` frame does not move the grid; a border that changes a box's outer size (`content-box`, outlines, strokes drawn outside a shape) is measured on the outer size. A border width itself (1, 2 px) is never reported.
3. **Tolerance for centred text in a grid box.** Material allows type off the grid when it is centred within a component. Proposal, one rule: the text-edge check applies only to start-aligned text. Text is exempt from it when its computed `text-align` is `center`, `right` or `end` (aligned by CSS), or when its first line box is centred in its parent within 1 px on both sides (centred by layout, such as flex or grid centring). Exempt text is never reported itself; its parent is measured by the box checks instead, as an exception to their "own background, border or shadow" condition: the parent is measured even when it has none of these. So centred text in an on-grid parent gives no finding, and centred text in an off-grid parent gives one finding, on the parent. The pilot reached the same place: its remaining off-grid items were only centred text in grid boxes, baseline units, a right-aligned page number and a stroke inset.
4. **Slide columns and margins versus web.** The web systems scale: Material uses 12 columns with 200dp margins at 1240 to 1439dp, and Carbon 16 columns of 64 px with 16 px margins at 1056 px. A slide is a fixed 1280 by 720 canvas, not a viewport, so it takes the fixed grid: 64 px margins, 18 major columns of 64 px across the 1152 px content width, 8 px fine lines, no gutter (Carbon's gutterless grid, with padding hung outside the text). Text left edges fall on 128, 384, 640, 896 and the other multiples of 64. 720 is not a multiple of 64 (11.25), so the vertical rhythm is checked on 8 only; majors apply to the horizontal axis. For responsive web, the major columns are the product's own layout grid where its tokens declare one, resolved to actual column start positions at each captured width; otherwise there are no majors: the gate draws and measures only the fine grid on the declared base and skips the major-column check (Q2, Q4).

## Proposal

### 1. Overlay snippet: `scripts/grid-overlay.js`

One expression, like the other snippets, passed to the host's page-evaluation tool. It draws the grid over the page under review:

- fine lines every `base` px on both axes, and a major line at each position in `majors` (none when the grid profile has no majors), in two muted colours at low opacity, plus a stronger line on each content margin;
- origin, size and scale from the grid root of the current grid profile (see "Grid profile"), so a slide scaled to fit the window still shows its own grid;
- `pointer-events: none`, fixed above the page, so clicks and keyboard passes behave as without it;
- a second run removes it (toggle). It reports `{"snippet":"grid-overlay","on":true|false,"root":...,"majors":<count>}`, or `{"on":false,"reason":...}` when it cannot draw (no grid root found, a root with no box, a page that is not HTML).

It changes the review tab's rendered DOM only: one element with a fixed `data-fnl-grid` attribute, which it removes on the next run. It writes no source file, storage or network. This is a narrow exception to the current snippet rule ("no change to the DOM"), so it is listed apart from the measurement snippets and owner question Q3 settles it.

When the product already ships its own overlay (a `g8` class on `<html>` or a `?g8` query, as the pilot's mocks did), the gate may use it only after checking that it shows the resolved grid profile at the captured width: the same root, scale, base, margin, and major positions or their absence. Otherwise it uses `grid-overlay.js`; if neither can show the profile, grid imagery is `unverified` for that width, with the reason. The gate never adds such a toggle to the product.

### 2. Off-grid snippet: `scripts/grid.js`

A read-only measurement snippet beside `contrast.js` and `targets.js`, with the same contract: one expression, no network, no storage, no navigation, no DOM change, JSON out and `"uncertain": true` where a reading cannot be trusted. It caps its results at 300, like `targets.js`.

It measures, in canvas pixels relative to the grid root (dividing by the root's scale, never resetting the page's transform):

| Check | Reports |
| --- | --- |
| Box position and size | Each visible box (own background, border or shadow), and the parent of each exempt text (open point 3) whatever its paint, whose left, top, width or height is not a multiple of the base unit, with the nearest grid value. |
| Spacing | `padding`, `margin`, `gap` and `row-gap`/`column-gap` values that are not multiples of the base unit. |
| Line-height | Computed line-heights not on the profile's `lineStep`: 8 on a fixed canvas, 4 on web (Q1). |
| Text left edge | Only when the profile has majors: the first line's left edge (from a text range, not the box) of start-aligned text that is not on a major position, with the nearest one. Text aligned by CSS (`center`, `right`, `end`) or centred by layout within 1 px is exempt and its parent box is measured instead (open point 3). |
| Icons | Frames of 48 px or less with an `svg`, `img` or icon font: frame size and position on the grid and on whole pixels; the glyph inside is not measured (open point 2). |
| Charts | In an `svg` larger than 48 px: frames, panels and `text` positions on the base unit; axis-tick positions against the base unit and, when the profile has majors, against the majors. Data marks (bubble centres, bar ends, threshold markers) follow the data and are not measured (lesson 10). |

Each result carries `severity` (see "Grid mode") and a `rule` name, so the report can cite it. Sub-pixel values within 0.5 px of the grid are reported as `subpixel`, low, because they come from rounding, not from a design value.

**Grid profile.** The overlay and the measurement share one grid profile per captured width, so what the reviewer sees is what the snippet measures. Snippets take no arguments today; both read one optional global, `globalThis.__fnlGrid = { root, base, majors, margin, lineStep }`, which the reviewer sets with a one-line evaluation before running them at each width. Reading it changes nothing, and it holds a selector and numbers only.

- `root`: a selector for the grid root (the slide element, or the page's layout container).
- `base`: the fine unit, 8 by default, 4 when the repository's tokens declare 4 (Q4).
- `majors`: a list of x positions, in root pixels, where text may start, or `null` for no majors.
- `margin`: the content margin, drawn as a stronger line.

- `lineStep`: the line-height step, 8 on a fixed canvas and 4 on web (Q1).

Every check that depends on majors (text edges, chart ticks, major lines in the overlay) is skipped when `majors` is `null`. The reviewer resolves the profile before each run:

- **Fixed canvas**: base 8, line step 8, margin 64, and majors every 64 px from the margin across the content width (64, 128, ... 1216 on a 1280 px slide). A fixed canvas measured without its resolved profile is `unverified`; the defaults below are for web only.
- **Web with grid tokens**: base from the tokens, line step 4, and majors resolved to the actual column start positions at that width, from the tokens' column count, column width, gutter and margin, or from the layout container's computed `grid-template-columns` together with its `column-gap`, padding and the track origin (including any offset from `justify-content`): the track sizes alone give widths, not positions. A grid with gutters gives a column start list, not one period. The profile is resolved again at each breakpoint the responsive mode captures, because the columns change there.
- **Web without grid tokens**: base from the tokens (default 8), line step 4 and `majors: null`. The overlay draws no major lines and `grid.js` skips the text-edge check.

Without the global, both snippets use the document root, base 8, no majors, margin 0 and a line step of 4, and say so in their output, so a missing profile never produces a major-column finding.

### 3. Grid mode in `ui-review-gate`

A new mode file, `references/grid.md`, beside audit, forms, responsive and accessibility.

- **When it runs:** every slide, artifact or chart with a fixed canvas; a web change when the repository's design tokens declare an 8 px base (or a 4 px base, read as such, Q4) or when the user names it. It runs with **audit** and **responsive** where those run: audit reads the existing spacing scale, and responsive runs the grid check at each width it captures. Enforcer for mode selection: agent judgment, advisory.
- **Evidence:** the delivery images that [visual evidence](../../skills/ui-review-gate/references/visual-evidence.md) requires stay required, captured as it says (native export for slides, native rendering for non-HTML artifacts), and a missing one still leaves the visual verdict **BLOCKED** (step 4). Grid evidence is extra: where the surface renders in the review browser, one capture with the grid on beside the delivery capture, labelled as such (step 3), and the `grid.js` result. Grid evidence is never required for the merge verdict. The grid pass is reported as one of:
  - `n/a`, with the reason, when neither grid operation applies to the surface: the surface exists only as a native export (a slide deck exported from its authoring tool, a PDF) or a non-HTML artifact, with no HTML render to overlay or measure;
  - `unverified`, with the reason, when a grid check applies but could not run, or when only one of the overlay and the measurement worked;
  - `on`, when both ran on the resolved profile.

  Neither `n/a` nor `unverified` blocks. Grid mode waives no other check: on web, no browser still leaves the run **BLOCKED** under `SKILL.md` step 4 for the non-grid web checks. Enforcer for evidence: agent judgment, advisory.
- **Rules:** the off-grid checks above, the lessons below that a grid shows, and the owner's airy web defaults from Q1 as design guidance (advisory).
- **Severity:** off-grid positions, sizes and gaps are `medium`; a text left edge off a major position is `medium`; `subpixel` is `low`. Nothing in grid mode is `blocking` (Q5, settled).
- **Disposition:** `review-gate` applies its blocking rule at every severity, so grid findings go under `### Deferrable` with that reason (Q5): a grid finding alone never makes the verdict `REWORK`. This waives nothing else: a finding from another mode, or a defect a grid capture happens to show that blocks on its own terms (clipped text, overlap, broken layout), keeps its own disposition.
- **Receipt:** the receipt line gains `grid=<on|n/a|unverified>`, and the counts include grid findings.

### 4. The grid on, then off

Rule: design and review with the grid on; the owner's final look is with it off.

- The designer, or the implementer, keeps the overlay on while placing and adjusting.
- The UI reviewer reads grid findings from the grid-on captures, and the verdict and the anti-slop read from the delivery captures, which are grid-off.
- When work goes to the owner for a decision on a component, it goes one component at a time with the grid on (lesson 5). The owner's final look at the finished set is with the grid off; the gate never ships a deliverable with the overlay on.

Enforcer: agent judgment, advisory. The receipt's `grid=` field records whether grid evidence was taken.

## Review lessons (owner, 09/12/2026)

Each lesson becomes an advisory rule in `ui-review-gate` (Q8), with the file it lands in and its enforcer, as the root [CLAUDE.md](../../CLAUDE.md) "Conventions" requires.

| # | Lesson | Rule | Lands in | Enforcer |
| --- | --- | --- | --- | --- |
| 1 | Text starts on a major column; a box hangs its padding outside the text. | Where the grid profile has majors, start-aligned text (not exempt under open point 3) starts on a major position; a filled or bordered box extends its padding outside the text, so the text edge, not the box edge, aligns. Matches Carbon: type against the padding, never on it. Without majors the rule does not apply. | `grid.md` | `grid.js` reports text edges off a major position (script evidence); whether the box hangs its padding is agent judgment, advisory |
| 2 | One colour family per highlighted cluster. | A highlighted group (a bar and its label, a stage and its tag, a callout and its marker) uses one colour family; a second hue inside the cluster is a finding. | `anti-slop.md` | Agent judgment, advisory |
| 3 | Inspect small marks at 2 to 4x zoom before claiming done. | Marks under 24 px (legend keys, hatches, markers, icons, stroke joins) are inspected in a 2 to 4x zoomed capture (the host's zoom action, or a capture at device scale 2 to 4) before the review says done. | `visual-evidence.md` | Agent judgment, advisory |
| 4 | Fix a footer that crosses a full-height panel by moving the footer, never by shortening the panel. | When a footer or source line runs across a full-height panel, move the footer (beside the panel, on the same grid); do not cut the panel short. | `grid.md` | Agent judgment, advisory |
| 5 | Show the owner one component at a time, with the grid on. | Owner reviews during design go one component at a time, grid on; the finished set goes once, grid off (section 4). | `visual-evidence.md` | Agent judgment, advisory |
| 6 | Choose the chart form by data shape. | Choose the form from the data's shape before styling it: a branching story (Given / When / Then with alternative outcomes) is a flowchart, not a table or a list of cards; parts of a whole are a stack, a ranking is a horizontal bar. | `anti-slop.md` | Agent judgment, advisory |

Six more lessons from the same pilot's review (09/12/2026), relayed as lessons rather than owner decisions, join the table as advisory reviewer judgment in grid mode:

| # | Lesson | Rule | Lands in | Enforcer |
| --- | --- | --- | --- | --- |
| 7 | Main content stays off the slide head. | On a fixed canvas, the main content block does not start within one major row (64 px) below the head, and the free space above and below the content block is roughly even. | `grid.md` | Agent judgment, advisory |
| 8 | A title column moves with the content. | When the title sits in a column beside the content, the title's top aligns with the top of the first content box. | `grid.md` | Agent judgment, advisory |
| 9 | In bentos and lanes, text sits on the majors, not the box. | Default spacing in tiled layouts: 16 px between boxes, 32 px padding (24 px in small tiles), at least 8 px between two text lines in one tile; the text, not the box edge, sits on a major (lesson 1). | `grid.md` | Agent judgment, advisory; `grid.js` measures the text edges and the spacing values |
| 10 | Data marks may sit off the grid; the scale should not. | Data marks follow the data. Choose the axis scale and the labels so that ticks land on the base unit or a major (for example, 100 units = 192 px). | `grid.md` | Agent judgment, advisory; `grid.js` measures tick positions |
| 11 | Every fill uses the cluster's colour family. | Lesson 2 extends to hatch swatches, progress fills and band ramps: they use the colour family of the surface or cluster they sit in; a second hue (a mint fill on a teal surface, a slate fill in a teal cluster) is a finding. | `anti-slop.md` | Agent judgment, advisory |
| 12 | Drop slivers too narrow to read. | A segment too narrow to read (a one-unit hollow segment about 4 px wide renders as two blurred lines at zoom) is dropped or merged, and its value given in a label; check at 2 to 4x zoom (lesson 3). | `anti-slop.md` | Agent judgment, advisory |

## Plan

One pull request for code, after this spec merges.

1. `skills/ui-review-gate/scripts/grid.js` and `scripts/grid-overlay.js`.
2. `skills/ui-review-gate/references/grid.md` (the mode); lessons 1, 4 and 7 to 10 in `grid.md`; additions to `anti-slop.md` (lessons 2, 6, 11, 12) and `visual-evidence.md` (lessons 3, 5 and the grid-on, grid-off captures).
3. `skills/ui-review-gate/SKILL.md`: the mode list in "Steps"; the snippet table in "Measurements", with the overlay listed apart and the "read the page only, no change to the DOM" wording narrowed to the measurement snippets; the receipt line; the rule in section 4. Step 4's rule that a web run with no browser is BLOCKED stays unchanged.
4. Tests in `tests/test_ui_review_gate.py`, with `tests/ui_snippet_runner.js` extended: today it evaluates a snippet once against a read-only fake DOM without text ranges or mutation methods, so it gains first-line text rectangles, a root scale, and the append and remove calls the overlay needs, with two evaluations in one page. Cases:
   - on-grid and off-grid boxes, spacing values and a scaled root;
   - text: start-aligned on and off a major; CSS-centred, layout-centred and right-aligned text, each in an on-grid and in an off-grid parent, with one parent that has no background, border or shadow (measured, one finding when off-grid);
   - line-heights: 20 px on a fixed canvas (off-grid); 20 px and 28 px on web with an 8 px spacing base (no finding, so the line step is independent of the base); 22 px on web (off-grid);
   - profiles: web with a 4 px base and no majors, with a chart (no text-edge or tick findings, overlay draws no major lines); a declared grid whose column starts change between two widths; no profile set (defaults, no majors);
   - icons: an icon frame on and off the grid;
   - overlay: one `data-fnl-grid` element added, removed on the second run, nothing else changed; `on: false` with a reason when no root is found; a product overlay that does not match the profile is not used.

   `grid.js` joins the read-only snippet test. The fake DOM cannot prove real rendering, so the live run in step 6 stays required.
5. Docs that describe the product: `README.md` (skill table), `skills/help/references/skills/ui-review-gate.md`, `skills/help/references/map.md`, `CHANGELOG.md` under `Unreleased`, and [ui-review-gate.md](ui-review-gate.md) "Measurements".
6. A live run in the shared Chromium (attach over CDP, never launch) on a synthetic slide and a synthetic web page, with grid-on and grid-off captures, one native-only surface (grid pass `n/a`), and one web page where the overlay is made to fail while `grid.js` runs (grid pass `unverified`), neither blocking.

Review kinds for that pull request: code and security, from its changed files (`scripts/`, instruction Markdown and test fixtures classify as code before UI files), plus ui. Its router marker carries `add=ui` unless the changed-file floor `merge_check.py --kinds` prints already includes ui.

## Open questions for the owner

All eight are settled (see "Settled decisions"); the rows stay here for the record.

| # | Question | Recommended |
| --- | --- | --- |
| Q1 (settled 09/12/2026) | Line-heights: allow multiples of 4 for web body text on an 8 px base (as Material, spec.fm, Carbon and Tailwind's defaults do), and keep multiples of 8 on slides and fixed canvases? | Yes: 4 on web, 8 on fixed canvases. The owner settled a 4 px web step with airy defaults (see "Settled decisions"). |
| Q2 (settled 09/12/2026) | Major columns on responsive web: use the product's own layout grid when its tokens declare one, and otherwise skip the major-column check (fine grid only)? Or always 64 px from the content edge? | The product's grid, else skip. A 64 px major on a scaling web layout would flag correct pages. |
| Q3 (settled 09/12/2026) | May the overlay snippet add and remove one `data-fnl-grid` element in the review tab, as a narrow exception to "no change to the DOM"? | Yes, listed apart from the read-only snippets, with its own test. The alternative (drawing the grid onto the captured image) needs an image library the plugin does not ship. |
| Q4 (settled 09/12/2026) | Web products on a 4 px spacing scale (Tailwind's default step): measure them on 4 when their tokens say 4, or always on 8? | Read the repository's base; default 8. |
| Q5 (settled 09/12/2026) | Severity: keep every grid finding at `medium` or below, so grid mode never blocks a merge by itself? | Yes, for now; revisit after the grid mode has run on a few products. |
| Q6 (settled 09/12/2026) | When grid mode runs: automatically on slides, artifacts and charts with a fixed canvas, and on web only when tokens declare a base or the user asks? | Yes. |
| Q7 (settled 09/12/2026) | Lesson 5 and section 4 together: one component at a time with the grid on during design, and the finished set once with the grid off. Is that the order you meant? | Yes. |
| Q8 (settled 09/12/2026) | The six lessons: land them as advisory rules in `ui-review-gate` (all agent judgment except the text-edge measurement), or keep lessons 2 and 6 out of the gate, as design guidance only? | In the gate, advisory. |

## Out of scope

- Snapping or fixing values automatically: the gate reports, the implementer fixes.
- Native app screens: the overlay and snippet run in a browser; a native screen is reviewed from its captures only.
- A grid for print or PDF output.
- Adding a `?g8` toggle or grid CSS to a product.

[m2-spacing]: https://m2.material.io/design/layout/spacing-methods.html
[m2-icons]: https://m2.material.io/design/iconography/system-icons.html
[m2-grid]: https://m2.material.io/design/layout/responsive-layout-grid.html
[specfm]: https://spec.fm/specifics/8-pt-grid
[carbon-2x]: https://carbondesignsystem.com/elements/2x-grid/overview/
[carbon-spacing]: https://carbondesignsystem.com/elements/spacing/overview/
[atl-spacing]: https://atlassian.design/foundations/spacing
[apple-layout]: https://developer.apple.com/design/human-interface-guidelines/layout
[tw-theme]: https://tailwindcss.com/docs/theme
[tw-font]: https://tailwindcss.com/docs/font-size
[figma-grid]: https://help.figma.com/hc/en-us/articles/360040450513-Create-layout-grids-with-grid-styles
