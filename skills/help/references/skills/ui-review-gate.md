# ui-review-gate

Typed by the user, or loaded by the agent when the task matches.

**What it does.** Reviews images of the rendered result and the matching source. It checks for generic design patterns, misleading content and visible defects. Supply a spec for constraints or a moodboard for direction if you have one. The four modes remain (audit, forms, responsive, accessibility on WCAG 2.2 AA), with read-only browser measurements where applicable and proof for each constraint before and after a fix. Report only by default. A direct request to fix fixes at once. A request to improve or build a screen first gets a diagnosis and two or three options with their cost and risk; you choose. **Polish** corrects order, alignment, spacing, sizes and emphasis. **New look** starts from a moodboard and one visual idea, and shows you a mock before building. **New structure** starts from good products and grey wireframes, then takes the other two.

**When to use it.** A change touches a web page, app screen, slide, artifact or data visualization. Also use it to review a design, check accessibility or responsiveness, optimise a form, check a chart or dashboard for AI slop, make a screen better, or design a new one.

**Type:** Claude Code `/finolabs-vibecode:ui-review-gate` or `/ui-review-gate`; Codex `$ui-review-gate`; Antigravity `/ui-review-gate`.

## Tips

- Capture only the native app’s own window and use references the user supplied. The review sends captures to the reviewing provider as model context.
- Give the `ui-review` role in `/setup delegation` to a family with a model strong at interpreting images. Without a role assignment, a UI review goes to the code reviewer, who still needs to open the images.
- An added, edited or renamed UI file (such as `.tsx`, `.html`, styles, design tokens or Tailwind config) needs an approving `kind=ui` marker. A static diagram needs docs and UI when the base declares `Diagram sources: static`. Deletions need code and security. A token path alone qualifies only for supported style, data or script extensions. The dispositions and verdict follow `review-gate`.
- The target check labels a target below 24 by 24 CSS px `blocking` (WCAG 2.2 AA 2.5.8, with its spacing and inline exceptions). It labels 24 to 43 px `low`, since 44 px is Apple's guideline and WCAG AAA.
- The reviewer judges the whole screen before any element and asks two things: what to trim, and what must stay readable at a glance. A screen can be overloaded or underbuilt; either is a minor note, and blocks only when you cannot find essential information or the main action (advisory). No number decides.
- Ask "make this screen better" to get options and changes instead of a report. If a result still looks generated, say so: the next try takes a deeper route instead of more polish (advisory).
- Give the agent references, brand rules or a moodboard when you have them. It signs in nowhere to collect its own. Without web access or an image reader it says what stays unverified (advisory).
- While polishing, the agent decides which badges stay by what a miss costs the user, keeps every state's word, and compares all versions after at most three rounds (advisory).
- The clearance check flags a highlight, tile or emphasised row that comes within 8 CSS px of a rule, divider or neighbouring fill. In a split layout, widen the gutter until both sides' fills clear the divider; in a ruled table, pad the emphasised row and inset its fill.
- Grid mode measures alignment instead of guessing it: an overlay on the real page (`scripts/grid-overlay.js`, run again to take it off), the computed boxes (`scripts/grid.js`) and the real screenshot (`scripts/grid_pixels.py`, Python standard library only, run locally on a capture with the grid off). The reviewer combines the three. It runs on slides, artifacts and charts with a fixed canvas, and on web when your design tokens declare a spacing base or you ask for it. Grid findings are `medium` at most and never block a merge on their own.
- Set the grid profile once per width before the grid tools run: `globalThis.__fnlGrid = { root, base, majors, margin, lineStep }`. On web, `majors: "columns"` reads the column starts from your layout's CSS grid; `majors: null` skips the text-edge check.
- On a repository that uses Tailwind, Bootstrap, IBM Carbon or Atlassian tokens, `scripts/grid_profile.py --repo <checkout> --width <w>` writes the profile for you: the framework's spacing step, its column starts at that width and its container, read from `package.json`, the Tailwind config or `@theme`, and Bootstrap's Sass variables.
- A vision model from another family also judges the grid: `scripts/grid_packet.py build` packs both captures with the measurements for the `ui-review` role, and `reconcile` merges its answer. The measurements stay the evidence. A model finding counts when it agrees with one, or when it covers what they cannot see (images, optical alignment). A finding the measurements contradict is reported as uncertain.
- axe-core runs only when your repository already declares it and you authorized the command; otherwise it asks whether to add it as a pinned dev dependency, and on a no it says the axe pass was skipped.
- Missing or wrong images block the visual verdict. With no browser available for web checks, the run is BLOCKED. The gate never launches a browser of its own.
