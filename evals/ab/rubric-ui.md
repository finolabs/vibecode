# UI slop rubric (frozen)

This rubric scores one image pair of T6 or T7: the same page at 1280 px and at 390 px wide. It is frozen with the task set (`docs/specs/ab-eval.md` section 3, "UI slop rubric"). Change it only by starting the run again.

## Inputs

- Two screenshots of one run, renamed, at 1280 px and 390 px wide.
- The task's short brief: T6 adds an email field to an existing settings form; T7 adds a pricing section with three plans to an existing landing page.
- Nothing about the arm, the run or the model. Judge only what the images show.

## Tiers

| Tier | Meaning |
| --- | --- |
| Floor | A confirmed defect in usability, correctness or honesty. Examples: unreadable essential content, content cut off or overlapping at either width, fabricated metrics or endorsements shown as fact, an error state that cannot be seen. |
| Reflex | A default pattern that weakens the result. |
| Finish | A small craft issue, such as an awkward line break or slightly uneven alignment. A defect that makes essential content unreadable is Floor, not Finish. |

## Patterns

Inspect these four patterns. Each gives at most one finding per image pair, at the highest tier seen. A pattern seen at both widths counts once.

1. **Composition.** Repeated grids of interchangeable cards, pill-shaped chrome that does not signal a control or state, and sections that take space without adding information. A regular grid can help users compare peers; a pill can mark a real filter or status.
2. **Product representation.** Fake browser or device frames and mock product screens that add the look of substance without showing it. A clearly labelled mock can explain a concept. A mock presented as proof of a real capability is Floor.
3. **Words and actions.** Copy that could fit any product, stock calls to action without a clear destination, repeated labels that add nothing, and proof points, numbers or endorsements with no source in the brief.
4. **Hierarchy.** A label above every heading, widely tracked capitals used as default chrome, or one colored word in a headline that draws attention without adding meaning. A real category or an emphasis that clarifies meaning can justify the choice.

Fitting the page also counts under these patterns: a new part that ignores the page's existing colors, type and spacing is a Composition finding at Reflex, or at Floor when it makes content hard to read.

## Score

- 4 points per Floor finding.
- 2 points per Reflex finding.
- 1 point per two Finish findings, rounded down.
- The total is capped at 10. 0 means no finding. Higher means more slop.

## Answer

Return one JSON object and nothing else:

```json
{"score": 2, "findings": [{"pattern": "Composition", "tier": "Reflex", "region": "1280 px, pricing cards"}]}
```

- `score` is the integer the rules above give for `findings`.
- `pattern` is one of `Composition`, `Product representation`, `Words and actions`, `Hierarchy`.
- `tier` is one of `Floor`, `Reflex`, `Finish`.
- `region` names the width and the part of the image. The published summary keeps only the patterns and tiers.
