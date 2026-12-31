# Anti-slop criteria

Enforcer for every rule in this file: agent judgment (advisory).

Open the rendered images first, and say what the result already does well. Use lint and measurements as evidence, not as the verdict. A tell is not a defect: name the cost to the user, never that it looks AI-made. A stock look (gradient, glow, side stripe, emoji icons, cream with serif) is a Finish note unless it costs the user something.

## Whole screen first

Before judging any element, open the full view at its normal size. Note the user's task, what the eye lands on first, and what the screen already does well for that task. Then answer both in the report. What does not serve the task, such as a repeated fact, a helper sentence or the same button on every row (the answer may be empty)? What must the user still read at a glance, without opening anything or learning a sign, such as each item's state in words and colour, groups, visible filters and names?

Judge each class of element, not each instance: estimate how often it appears from the capture, and check the source when the exact number matters. No number, high or low, is a target or verdict: a dense screen that serves its task is not a defect, and a falling count alone is no improvement.

A screen is **overloaded** when the rest hides the task or the exception. It is **underbuilt** when a question it should answer at a glance needs a click, guess or memory, groups or controls have no visible boundary, or two states look the same. Either is a Finish note, and Floor only when the user cannot find essential information or the main action. In a report-only review, suggest a trim, not a new layout: one step down the ladder in [improve.md](improve.md) at a time, compared with the earlier version. A change to the screen follows `review.md` "Choose the route" and may change the layout. Advise showing the owner one or two screens before changing all. Always report Floor defects and accessibility failures.

A cut keeps each item's state, information needed for a decision, accessible names, error recovery and required notices. A mark that stays can be read without memory: by a word, a legend, or a name reachable by keyboard and touch. A picture cannot show such a name, so check the source before you report it missing, and mark it unverified when you cannot. Two states that lead to different actions stay distinguishable.

## Tiers

| Tier | Severity | Disposition |
| --- | --- | --- |
| Floor | `blocking` | A confirmed defect in usability, correctness or honesty blocks approval. Examples include unreadable essential content, fabricated metrics or endorsements shown as fact, or a form that reports success when no submission occurred. |
| Reflex | `high` | A default pattern that weakens the result needs a fix or a waiver on the record. For a waiver, cite what the image and source show, and explain why keeping the pattern serves this audience or task. An unanswered Reflex is not approval and is never filed under `### Deferrable`. |
| Finish | `low` | Small craft issues, such as an awkward line break or slightly uneven alignment, are notes and never block on their own. A defect that makes essential content unreadable is Floor, not Finish. |

## Patterns to inspect

- **Marks.** State in words and colour is content where users scan for it, as in a management table, board or calendar. Keep it, for normal states too. Question a mark that repeats a fact shown beside it or tells the user nothing they use. A mark that stays keeps a cue besides colour.
- **Once per view.** Show each fact once per view, next to the action it supports. Sameness is by meaning, not by value: two metrics that both read 95% are not a repeat.
- **Words.** Remove a sentence the user can act without, and implementation facts such as hashes, raw sizes and internal names. An explanation that prevents a mistake stays. Flag copy that could fit any product and stock calls to action without a clear destination.
- **Proof.** Trace proof points, numbers and endorsements to their sources. A success message proves only what was displayed. Check the actual outcome before claiming that a form sent anything or that its confirmation was false.
- **Row actions.** An action repeated on every row or card moves to the row itself, a menu or a bulk action, and stays reachable by keyboard and touch. One filled main action per view.
- **Cards and icons.** Keep a card that groups what belongs together; question one that only decorates. Keep an icon for a control, state or type; question one that only repeats the text beside it, unless it is a state's cue besides colour. Flag sections that take space without adding information.
- **Numbers.** Question a count, time or tile that no decision uses. A part that does not apply, such as an empty batch bar, can be hidden.
- **Product representation.** Flag fake browser or device frames and mock product screens that add the appearance of substance without showing it. A clearly labelled mock can explain a concept. A mock presented as proof of a real capability is a Floor defect when the misrepresentation is confirmed.
- **Hierarchy.** Look for a label above every heading, widely tracked capitals used as default chrome, or one coloured word in a headline drawing attention without adding meaning. On a working screen, look for signs of a presentation: its state as a headline sentence, the next item larger than its row, a small sentence under every title, or large type filling spare room. A real category, a design-system convention or an emphasis that clarifies meaning can justify the choice.

## Apply by surface

For slides, boards, charts and dashboards, also read [charts.md](charts.md).

| Surface | What to look for |
| --- | --- |
| Web | Can visitors tell what the page offers, trust its proof and find the real next action? Check where decorative bands, copy and repeated calls to action interrupt that path. |
| App | Can users see the primary action, scan dense information and distinguish states? Repeated rows help scanning, as does a state on each; repeated buttons seldom do. A callout or badge keeps one colour family, and a mark in its fill stays at least 8 px from the edge. Avoid judging a working screen by landing-page conventions. |
| Slides | Give each slide one main idea. Flag filler bullets and decoration that compete with it. Check that the takeaway and supporting evidence are readable at presentation size. |
| Artifacts | Check that headings, reading order and page breaks serve the actual document or output. Flag generic modules and recurring ornament that make information harder to find. |
| Charts and dashboards | Check the marks against the data and the scales against the claim. Bars need a zero baseline. Label units and disclose zoomed or truncated scales where appropriate. Flag misleading comparisons, missing context that changes the reading, and fabricated data as Floor when confirmed. Treat gauges, heavy grids, 3D effects or crowded series as Reflex when they obscure what matters. |

## Report

For each finding, give its tier, the labelled image and exact region, the source location (file and line, or the native slide, layer or object), and the user impact. State what to fix or record the waiver with its evidence. A visual finding also names the target state (what leads and how it reads), what gives way and where its facts go, what must survive at a glance, and how to check it in the next capture. Separate what the image shows from behavior verified by source tracing or an authorized interaction. Mark behavior that was not verified as unverified.
