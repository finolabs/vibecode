# Anti-slop criteria

Enforcer for every rule in this file: agent judgment (advisory).

Open the rendered images first, and say what the result already does well. Use lint and measurements as evidence, not as the verdict. A tell is not a defect: name the cost to the user, never that it looks AI-made. A stock look (gradient, glow, side stripe, emoji icons, cream with serif) is a Finish note unless it costs the user something.

## Whole screen first

Before judging any element, open the full view at its normal size. Write down the user's task here, what the eye lands on first, and what on the screen does not serve that task. List what to remove, merge, reduce to plain text or show only on demand, in that order; an empty list needs a reason. Judge each class of element with its count (a status pill in table cells, 36), not each instance. When the rest hides the task or the exception, report the screen as **overloaded**: Reflex, or Floor when the user cannot find essential information or the main action. Counts from `scripts/density.js` support the finding; no number decides it. A count that fell proves nothing until the first look confirms it, since marks can change form and escape the count. Many things that serve the task are not overload.

Report an overloaded screen before any other finding. Hold back Reflex and Finish findings on elements in the remove list, since the cut settles them. Floor defects and accessibility failures are always reported.

A cut keeps information needed for a decision, accessible names, error recovery and required notices. A mark that stays can be read without memory: by a word, a legend, or a name reachable by keyboard and touch. A picture cannot show such a name, so check the source before you report it missing, and mark it unverified when you cannot. Two states that lead to different actions stay distinguishable.

## Tiers

| Tier | Severity | Disposition |
| --- | --- | --- |
| Floor | `blocking` | A confirmed defect in usability, correctness or honesty blocks approval. Examples include unreadable essential content, fabricated metrics or endorsements shown as fact, or a form that reports success when no submission occurred. |
| Reflex | `high` | A default pattern that weakens the result needs a fix or a waiver on the record. For a waiver, cite what the image and source show, and explain why keeping the pattern serves this audience or task. An unanswered Reflex is not approval and is never filed under `### Deferrable`. |
| Finish | `low` | Small craft issues, such as an awkward line break or slightly uneven alignment, are notes and never block on their own. A defect that makes essential content unreadable is Floor, not Finish. |

## Patterns to inspect

- **Marks.** A badge, pill or status icon marks an exception or something to act on. A normal state is plain text or nothing. When most rows of a list carry a mark, that is a finding. A mark that stays keeps a cue besides colour. In a column that users filter or compare by, a quiet mark on every row can be right.
- **Once per view.** Show each fact once per view, next to the action it supports. Sameness is by meaning, not by value: two metrics that both read 95% are not a repeat.
- **Words.** Remove a sentence the user can act without, and implementation facts such as hashes, raw sizes and internal names. An explanation that prevents a mistake stays. Flag copy that could fit any product and stock calls to action without a clear destination.
- **Proof.** Trace proof points, numbers and endorsements to their sources. A success message proves only what was displayed. Check the actual outcome before claiming that a form sent anything or that its confirmation was false.
- **Row actions.** An action repeated on every row or card moves to the row itself, a menu or a bulk action, and stays reachable by keyboard and touch. One filled main action per view.
- **Cards and icons.** Use rows before cards. Keep a card for a separate object, and an icon for a control, a state or a type. An icon that only repeats the text beside it goes, unless it is the cue besides colour of a state. Flag sections that take space without adding information.
- **Numbers.** Keep a count, time or tile only when it changes a decision. Hide a part that does not apply, such as an empty batch bar or a zero count on every row.
- **Product representation.** Flag fake browser or device frames and mock product screens that add the appearance of substance without showing it. A clearly labelled mock can explain a concept. A mock presented as proof of a real capability is a Floor defect when the misrepresentation is confirmed.
- **Hierarchy.** Look for a label above every heading, widely tracked capitals used as default chrome, or one coloured word in a headline drawing attention without adding meaning. A real category, a design-system convention or an emphasis that clarifies meaning can justify the choice.

## Apply by surface

For slides, boards, charts and dashboards, also read [charts.md](charts.md).

| Surface | What to look for |
| --- | --- |
| Web | Can visitors tell what the page offers, trust its proof and find the real next action? Check where decorative bands, copy and repeated calls to action interrupt that path. |
| App | Can users see the primary action, scan dense information and distinguish states? Repeated rows can help scanning; repeated controls and marks in them seldom do. Avoid judging a working screen by landing-page conventions. |
| Slides | Give each slide one main idea. Flag filler bullets and decoration that compete with it. Check that the takeaway and supporting evidence are readable at presentation size. |
| Artifacts | Check that headings, reading order and page breaks serve the actual document or output. Flag generic modules and recurring ornament that make information harder to find. |
| Charts and dashboards | Check the marks against the data and the scales against the claim. Bars need a zero baseline. Label units and disclose zoomed or truncated scales where appropriate. Flag misleading comparisons, missing context that changes the reading, and fabricated data as Floor when confirmed. Treat gauges, heavy grids, 3D effects or crowded series as Reflex when they obscure what matters. |

## Report

For each finding, give its tier, the labelled image and exact region, the source location (file and line, or the native slide, layer or object), and the user impact. State what to fix or record the waiver with its evidence. A fix that adds a visible element names what it removes, or says why nothing can go. Separate what the image shows from behavior verified by source tracing or an authorized interaction. Mark behavior that was not verified as unverified.
