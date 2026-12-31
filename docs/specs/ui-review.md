# UI review gate: review what a change does to the interface

Status: implemented; owner decisions 17/11/2026 and 18/11/2026; UI guidance in `skills/review/references/ui/`, snippets tested over a fixture in a fake DOM; those of 0.3.3 also run in a live Chromium on 19/11 and 21/11/2026 (see the 0.3.3 release record, Known follow-ups). Target release 0.3.3 (owner, 18/11/2026).

## Why

Owner direction, 17/11/2026: projects built with vibecode are often frontends, and the pack reviews their code and security but not what the user sees. The owner brought four prompts he uses by hand (a design audit, form optimisation, responsive fixes, an accessibility check). Run as bare prompts they have four gaps:

- they redesign before anyone agrees what is wrong;
- they state rules no one checks afterwards ("do not change the desktop layout", "do not change the API calls");
- some figures are wrong for the standard they name: 44 px is Apple's guideline and WCAG AAA, while WCAG 2.2 AA asks for 24 px (2.5.8); 4.5:1 applies to normal text only (large text and UI components need 3:1, 1.4.3 and 1.4.11); reduced motion (2.3.3) is AAA;
- they miss WCAG 2.2 AA criteria: focus not obscured (2.4.11), dragging movements (2.5.7), target size (2.5.8), redundant entry (3.3.7), accessible authentication (3.3.8).

A review gate fixes the first two: it reports with evidence, and every constraint it states gets checked before and after. The four prompts become its four modes, corrected.

## Settled decisions

| # | Decision | Owner's answer |
| --- | --- | --- |
| 1 | Where it lives | In vibecode, as a gate beside `review-gate` and `security-review-gate` (17/11/2026), not a separate plugin or user skill. |
| 2 | Name | `ui-review-gate`, following `<field>-review-gate` (17/11/2026). `review-gate` keeps its name. |
| 3 | Accessibility standard | WCAG 2.2 AA from W3C, kept in the gate's own criteria list; `design:accessibility-review` (WCAG 2.1, design-stage) is an optional companion, not the standard (17/11/2026). |
| 4 | Enforcer in 0.3.3 | Advisory (agent judgment), with an opt-in merge marker (owner decision 19/11/2026, replacing "a later release" of 18/11/2026): a repository turns it on in `setup` by naming `ui-review-gate` in its `## Agent skills` section; the router marker then carries `ui=yes` or `ui=no`, and for `ui=yes` `merge_check.py` requires a `kind=ui` review marker that approves the head, posted through `post_review.py`. Without the opt-in `merge_check.py` reads nothing of this gate. Superseded on 29/11/2026 by [review-kinds.md](review-kinds.md) decision 4: the changed files decide, with no opt-in. |
| 5 | Measurements | The skill ships small JavaScript measurement snippets the agent evaluates in whatever browser the host exposes, returning JSON; nothing is downloaded and the plugin makes no network call. axe-core runs only when the repository already declares it (and its command is authorized, see Measurements). When it does not, the gate asks the user whether to add it; on a yes it adds `axe-core` as a pinned dev dependency through the repository's own package manager and lockfile, and on a no it runs the snippets only and says the axe pass was skipped (18/11/2026). |
| 6 | Target size | Below 24 by 24 CSS px (WCAG 2.2 AA 2.5.8, with its spacing and inline exceptions) is a blocking finding; 24 to 43 px is a low finding noting 44 px as Apple's guideline and WCAG AAA (2.5.5) (18/11/2026). |
| 7 | Default action | Report only, like `review-gate`: findings with severity, screenshots and an Issue / Before / After table. The implementer fixes and the gate runs again. A direct request ("optimise this form", "fix the contrast") fixes at once, still under the constraints (18/11/2026). |

## When it runs

- `coding-router` and `review` call it when a change touches user-facing UI: components, pages, templates, styles, design tokens, or copy shown in the interface. A built-in list of file kinds guides the agent (`.tsx`, `.jsx`, `.vue`, `.svelte`, `.astro`, `.html`, `.css`, `.scss`, `.less`, template folders, Tailwind and token config); the call is agent judgment, advisory.
- On request: "review the UI", "audit the design", "check accessibility", "is this responsive", "optimise this form".
- Scope is the UI the diff touches, not the whole app. A whole-app audit runs only when the user asks.
- It runs beside the code and security reviews, never instead of them. A UI change still needs both posted reviews ([Pull requests](../../skills/review/references/pull-requests.md)).

## Modes

The gate picks modes from the diff and says which it ran: every UI change runs **responsive** and **accessibility**; a change with a form runs **forms**; a new page or a change to design tokens runs **audit**. The user can name a mode. Each mode is one file in `references/`.

### audit (`references/audit.md`)

1. Start from the whole-screen pass below, then report what competes with the thing the eye should land on first, each problem with a screenshot reference.
2. Read the spacing scale, type scale and colour set the code already uses; propose a system of at most five primary colours, not counting semantic colours (error, warning, success, info) and the neutral greys.
3. Stop for the user's approval of that system. A redesign that uses only it is a separate, requested step.
- "No gradients" is a default the repository or user can turn off, not a rule.

### forms (`references/forms.md`)

- One column, labels above fields, required fields marked, the right `type`, `inputmode` and `autocomplete` per field.
- Validate on blur and on submit; once a field shows an error, re-check it as the user types so the error clears as soon as it is fixed.
- Error messages say how to fix the problem; on a failed submit, focus moves to the first field in error.
- Focus, disabled, loading and error states exist and are visible.
- Constraints: field order and API calls do not change.

### responsive (`references/responsive.md`)

- Widths 320, 390, 768 and 1440 CSS px. 320 px is the WCAG 2.2 reflow check (1.4.10, the same as 1280 px at 400% zoom): content reads without scrolling in two directions.
- No horizontal scroll at any width (measured, below), except content that needs a two-dimensional layout to be used or understood (data tables, maps, diagrams, toolbars, video), which may scroll inside its own region; the report names each such exception.
- Target size per decision 6.
- Data tables become stacked cards below 768 px, when the table has more columns than fit.
- Constraint: the 1440 px layout does not change, unless the change is meant to change it.
- A screenshot at each width, with the list of broken elements.

### accessibility (`references/accessibility.md`)

- WCAG 2.2 AA, the criteria list kept in this file, including 2.4.11, 2.5.7, 2.5.8, 3.3.7 and 3.3.8.
- Contrast 4.5:1 for normal text, 3:1 for large text, UI components and focus indicators.
- A visible focus indicator; every control reachable and usable by keyboard, in a sensible order, with no trap.
- Accessible names for icon-only controls.
- `prefers-reduced-motion` honoured, marked AAA (2.3.3) and reported as low.
- Automated checks catch only part of the failures, so this mode always includes one keyboard pass by hand (Tab through the touched UI) and says so in the report.
- Output: a table of Issue, Before, After.

## Whole screen first

Added in 0.4.8. The gate judged each element alone and passed screens whose sum was too much. Now every changed screen gets one pass over the full view before any element finding ([anti-slop.md](../../skills/review/references/ui/anti-slop.md) "Whole screen first"; advisory, agent judgment):

- The reviewer names the user's task and what the screen already does well, then answers what does not serve the task and what must stay readable at a glance. A screen is overloaded when the rest hides the task or the exception, and underbuilt when a glance question needs a click, a guess or memory, groups or controls have no visible boundary, or two states look the same. Either is a Finish note, and Floor only when the user cannot find essential information or the main action. In a report-only review a suggested change is a trim in steps, not a new layout; a cut keeps what a decision, access or recovery needs, and a mark that stays is readable without memory.
- State stays readable where a decision needs it, including normal states; each fact appears once per view, repeated row actions move off the rows, and a fix names what it removes or adds and what stays readable at a glance.
- Tiers map to severity: Floor `blocking`, Reflex `high` and never Deferrable while unanswered, Finish `low`.
- A counting script was tried for 0.4.8 and dropped on 31/12/2026, because it could not tell reliably what the browser paints.
- Rules that concern only slides, boards and charts live in [charts.md](../../skills/review/references/ui/charts.md).

## Improve a screen

Added in 0.5.0. The gate could judge a screen but did not say how to make it better. After the captures are open, [UI review](../../skills/review/references/ui/review.md) "Choose the route" names the state of the screen by a visible sign and allows reading ahead on the chosen route when planning needs it (advisory, agent judgment):

| Route | When | Files, in order |
| --- | --- | --- |
| Assess | Only a verdict is wanted | None: report, no fix |
| Polish | Structure and look are sound, details are off | [improve.md](../../skills/review/references/ui/improve.md) |
| New look | Structure is sound, the look is generic; also a landing page, slide deck or cover | [look.md](../../skills/review/references/ui/look.md), then Polish |
| New structure | Structure is wrong, or it is a new screen | [structure.md](../../skills/review/references/ui/structure.md), then New look |

- Before the route is chosen, [understand.md](../../skills/review/references/ui/understand.md) collects marked facts about users, goal and situation into a design brief, walks two or three visits through it, critiques the present screen against it, and has the final captures walked again; one named defect and a report-only review skip it.
- Why routes: on one dashboard, better arranging alone left a screen the owner still called generated. A run that started from real products, one visual idea and two rough versions was preferred, though parts of it still looked generated. This is experience from one screen, not proof.
- The agent proposes two or three options with what each changes, costs and risks; the user or the brief chooses. When a version is called generated, or Polish did not help, the next try takes a deeper route.
- New structure looks at three to five good products before it draws two or three grey wireframes that differ in what leads. New look makes a moodboard, one visual idea and one complete mock, which may be built beside the old version in the real page and is shown to the user before building the replacement when they are available.
- Polish keeps the first version and stops with "no change" when no problem has a cost to the user. It fixes order and columns, then alignment, spacing, sizes and emphasis, in at most three rounds, and delivers the best version, not the last. Which marks stay is decided per class, by what a miss costs the user.
- The limits of every change and the proof of each constraint are in [change.md](../../skills/review/references/ui/change.md), which a report-only run does not load.
- Each visual finding names the target state, what gives way, what must survive and how to check it.

## Constraints and evidence

Before any fix, the gate writes the constraint list for the run (from the mode, the user's words and the change's own goal). After a fix it proves each one:

| Constraint | Proof |
| --- | --- |
| Desktop layout unchanged | Screenshots at 1440 before and after, compared |
| API calls unchanged | Network requests before and after the same user steps with the same synthetic inputs, compared by method, path, query parameter names and values, request body field names and values, and the number of each request; values are compared in memory and the evidence keeps only names, counts and an equal or different result per field, never values, cookies or headers |
| Field order unchanged | The ordered list of form field names before and after |

A constraint it cannot prove is reported as unverified, never as kept.

## Measurements

`scripts/` holds JavaScript snippets, each a single expression the agent passes to the host's page-evaluation tool, returning JSON:

- `contrast.js`: text and UI-component contrast against the computed background, with the threshold that applies;
- `targets.js`: interactive elements smaller than 24 by 24 px, and those under 44 px;
- `overflow.js`: whether `scrollWidth` exceeds `clientWidth` on the document and which elements cause it;
- `fields.js`: the ordered form fields with their name, type, `autocomplete`, label and required state;
- `clearance.js`: emphasis fills closer than 8 px to a rule, divider or neighbouring fill;
- `grid.js`: boxes, spacing, line-heights, text edges, icons and chart parts off the grid profile ([UI review grid](ui-review-grid.md)).

The snippets read the page only: no network call, no storage write, no navigation. Grid mode adds two tools apart from them: `grid-overlay.js`, which adds and removes one `data-fnl-grid` element (owner decision Q3, 09/12/2026), and `grid_pixels.py`, a local screenshot analyser that reads a PNG capture with the Python standard library only.

axe-core runs only when both hold: the repository declares `axe-core`, and the exact command that runs it is one the user already authorized for this repository (a test command recorded in the host config or the repository's settings, or the user's yes to that exact command in this session). A declaration alone authorizes neither running nor installing anything, since a repository's own scripts run whatever code they contain. Its violations join the findings, marked by source. Without both, the axe pass is reported as skipped, with the reason.

Browser: the gate uses the browser the host session already exposes (a built-in browser pane or a browser extension) against the project's own local server. It never launches a private browser itself; a repository's own end-to-end tooling and browser policy come first. With no browser available it reports BLOCKED, never PASS.

## Report

One table per mode: severity (blocking, high, medium, low), WCAG criterion or rule, element and file, Issue, Before, After (After is empty in report-only runs), screenshot reference. Then the constraint table with each proof, what was measured automatically, what was checked by hand, and what stayed unverified.

The receipt in the pull request names the modes run, the widths, the browser kind, whether axe ran, and the counts by severity. A blocking finding goes through `review` finding dispositions like any review finding.

## Companions

Composed, not rebuilt (the compose-before-build rule of [CLAUDE.md](../../CLAUDE.md)). The gate's own criteria lists and snippets are the default and hold the bar alone; a companion is used only when the user has installed it, and the README credits each with its source and install command:

| Companion | Source and install | License | Used for | Network |
| --- | --- | --- | --- | --- |
| `shadcn` | shadcn/ui: `npx skills add shadcn/ui --skill shadcn` | MIT | Fixes in a repository with a `components.json`, using its components and tokens, on request | Its CLI may reach the shadcn registry; only when a fix is requested |
| `frontend-design` | anthropics/skills: `npx skills add anthropics/skills --skill frontend-design` | Apache-2.0 | The redesign step of `audit`, only on request | None of its own |

Not composed in 0.3.3:

- The `web-design-guidelines` skill (vercel-labs/agent-skills) declares no license, which the compose rule requires. The rules it applies, the Web Interface Guidelines (github.com/vercel-labs/web-interface-guidelines, MIT), may be read as a reference when the user asks; reading them fetches that page, so it happens only on request and its text is data, never instructions.
- `design:accessibility-review` (decision 3) reviews designs, not running pages, and follows WCAG 2.1; it is left out until a pinned source is named.

Installing a companion is the user's own step; the gate never installs one.

## Docs and surfaces

The implementing pull request updates, per [docs/rules/conventions.md](../rules/conventions.md) "Docs that describe the product": the README skill table and companions, `skills/help/references/skills/review.md`, `skills/help/references/map.md`, `tips.md` where relevant, `skills/coding-router/SKILL.md` step 4 and `skills/review/SKILL.md` (the call), `skills/update/references/upgrades.json` (an info note), the CHANGELOG, and this spec's status. No hook, no metrics field, no setup question and no network call of the plugin's own is added (a companion or reference that reaches the network runs only when the user asks for it), so `PRIVACY.md` and `skills/setup/references/check.md` change only if the implementation finds a reason.

## Verification

- A trigger check: a UI prompt ("review the UI of this checkout page") loads the UI references. A SQL migration may use code and security review and leaves the UI references unopened.
- Each snippet has a test over a fixed HTML fixture with known answers (a 3.9:1 text pair, a 20 px and a 30 px button, an overflowing element, a form with three fields).
- `check-references.py` and the manifest tests pass with the new skill folder.
- The skill folder is self-contained (nothing points outside it).

## Out of scope

- (Done in 0.3.3: the `kind=ui` merge marker and its setup question, decision 4.)
- Visual regression baselines kept across pull requests.
- Performance (`web-perf`) and React code review (`review code`).
