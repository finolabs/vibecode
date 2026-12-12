# Anti-slop criteria

Enforcer for every rule in this file: agent judgment (advisory).

Open the rendered images first. Say what the audience needs to read or do and what the result already does well. Use lint and measurements as evidence, not as the verdict. Judge a pattern by its purpose and its cost to the user, not by whether it looks like the work of a particular tool.

## Tiers

| Tier | Disposition |
| --- | --- |
| Floor | A confirmed defect in usability, correctness or honesty blocks approval. Examples include unreadable essential content, fabricated metrics or endorsements shown as fact, or a form that reports success when no submission occurred. |
| Reflex | A default pattern that weakens the result needs a fix or a waiver on the record. For a waiver, cite what the image and source show, and explain why keeping the pattern serves this audience or task. An unanswered Reflex is not approval. |
| Finish | Small craft issues, such as an awkward line break or slightly uneven alignment, are notes and never block on their own. A defect that makes essential content unreadable is Floor, not Finish. |

## Patterns to inspect

- **Composition.** Flag repeated grids of interchangeable cards, pill-shaped chrome that does not signal a control or state, and sections that take space without adding information. A regular grid can help users compare peers. A pill can distinguish a real filter or status.
- **Product representation.** Flag fake browser or device frames and mock product screens that add the appearance of substance without showing it. A clearly labelled mock can explain a concept. A mock presented as proof of a real capability is a Floor defect when the misrepresentation is confirmed.
- **Words and actions.** Flag copy that could fit any product, stock calls to action without a clear destination, and repeated labels that add nothing. Trace proof points, numbers and endorsements to their sources. A success message proves only what was displayed. Check the actual outcome before claiming that a form sent anything or that its confirmation was false.
- **Repeated primary buttons.** A filled, saturated primary button on every card of a dense grid competes with the content even when contrast and target size pass. Use an outlined button for the repeated action, text only for the secondary action and one filled main action per view.
- **Colour families.** A highlighted cluster (a bar and its label, a stage and its tag, a callout and its marker) uses one colour family. So do the fills inside it: hatch swatches, progress fills and band ramps take the family of the surface or cluster they sit in. A second hue inside the cluster (a mint fill on a teal surface, a slate fill in a teal cluster) is a finding.
- **Chart form.** Choose the form from the data's shape before styling it: a branching story (Given / When / Then with alternative outcomes) is a flowchart, not a table or a list of cards; parts of a whole are a stack; a ranking is a horizontal bar.
- **Slivers.** A segment too narrow to read (a one-unit hollow segment about 4 px wide renders as two blurred lines at zoom) is dropped or merged, and its value given in a label. Check at 2 to 4x zoom.
- **Hierarchy.** Look for a label above every heading, widely tracked capitals used as default chrome, or one coloured word in a headline drawing attention without adding meaning. A real category, a design-system convention or an emphasis that clarifies meaning can justify the choice.

## Apply by surface

| Surface | What to look for |
| --- | --- |
| Web | Can visitors tell what the page offers, trust its proof and find the real next action? Check where decorative bands, copy and repeated calls to action interrupt that path. |
| App | Can users see the primary action, scan dense information and distinguish states? Repeated rows can help scanning. Avoid judging a working screen by landing-page conventions. |
| Slides | Give each slide one main idea. Flag filler bullets and decoration that compete with it. Check that the takeaway and supporting evidence are readable at presentation size. |
| Artifacts | Check that headings, reading order and page breaks serve the actual document or output. Flag generic modules and recurring ornament that make information harder to find. |
| Charts and dashboards | Check the marks against the data and the scales against the claim. Bars need a zero baseline. Label units and disclose zoomed or truncated scales where appropriate. Flag misleading comparisons, missing context that changes the reading, and fabricated data as Floor when confirmed. Treat gauges, heavy grids, 3D effects or crowded series as Reflex when they obscure what matters. |

**Rounded data fills (charts on slides and boards; agent judgment, advisory; owner lesson, 10/12/2026).** Square-cornered data fills read harsh. Bands and boxes take a small radius (6 px in the approved fix). A value bar is fully rounded, with a radius of half its height. Legend swatches match the rounding of the fills they stand for. Flag a data fill with zero radius.

**Marks inside a band (agent judgment, advisory; owner lesson, 10/12/2026).** A mark inside a filled band keeps at least 8 px from the band's edge. Flag a mark that hugs the edge of its container. `clearance.js` does not measure this case: it skips a fill nested inside another fill, and it reads CSS backgrounds only, not SVG `fill`. Check it on a 2 to 4x zoomed capture.

**KPI strip repeats (dashboards and slides; agent judgment, advisory; owner lesson, 10/12/2026).** When a KPI strip must not repeat a number that the body shows, decide a repeat by metric identity: the same label or meaning. Equal values and shared data ids do not decide it. Two different metrics that both read 95% are not a repeat, and both stay. When the same metric appears in the strip and again in a body column, the body copy drops its figure and keeps its metric sentence. Its empty figure slot keeps the row's alignment on the grid.

## Report

For each finding, give its tier, the labelled image and exact region, the source location (file and line, or the native slide, layer or object), and the user impact. State what to fix or record the waiver with its evidence. Separate what the image shows from behavior verified by source tracing or an authorized interaction. Mark behavior that was not verified as unverified.
