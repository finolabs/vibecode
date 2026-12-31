# responsive mode

Runs on every UI change. Enforcer: agent judgment, advisory.

## Widths

Check at 320, 390, 768 and 1440 CSS px, resizing the host's browser viewport (or its device emulation) for each, and take a screenshot at each width. 320 px is the WCAG 2.2 reflow check (1.4.10, the same as 1280 px at 400% zoom): content reads without scrolling in two directions.

## What to check

- **No horizontal scroll** at any width: run `scripts/ui/overflow.js` at each width. `horizontalScroll: true` is a finding, and its `culprits` are the elements to fix. Content that needs a two-dimensional layout to be used or understood (data tables, maps, diagrams, toolbars, video) may scroll inside its own region; `scrollRegions` lists them, and the report names each one it accepts as an exception and why.
- **Target size**: run `scripts/ui/targets.js` at 390 and 320 px; classes as `review.md` "Measurements" says.
- **Data tables** become stacked cards below 768 px when the table has more columns than fit; a table kept as a table below 768 px is one of the named scroll-region exceptions.
- **Clearance**: run `scripts/ui/clearance.js` at each width. An emphasis fill that hangs outside its text (a highlight, tile or emphasised table row) keeps at least 8 CSS px from every rule, divider and neighbouring fill; each pair it reports is a finding (`high` only when the gap is 0 because the fill crosses a rule or another fill; a gap of 0 marked `boundary`, where the rule runs along the fill's whole edge outside it, such as a band under a nav's bottom border or a selected row between its dividers, is `uncertain` and confirmed by eye; any other gap under 8 px is `medium`). In a split layout, size the gutter so the fills on both sides clear the divider; in a ruled table, pad the emphasised row and inset its fill 8 px from the rules above and below. Confirm `uncertain` pairs (rounded corners, transforms, background images, two adjacent fills) by eye on the screenshot; striped rows or a fill that is meant to run edge to edge inside its own cell are not findings when the screenshot shows that.
- **Broken elements**: per width, list every element that overlaps another, is cut off, wraps into an unreadable state or disappears without an equivalent.

Severity: horizontal scroll at 320 px without an accepted exception is `blocking` (1.4.10); at the other widths `high`.

## Constraints

- The 1440 px layout does not change, unless the change is meant to change it. Proof: screenshots at 1440 before and after, compared ([change.md](change.md) "Constraints and evidence").

## Output

A screenshot reference for each width, with the list of broken elements at that width, then the mode's findings table.
