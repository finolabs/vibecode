# Improve a screen

Enforcer for every rule here: agent judgment (advisory). A "working default" is practice, not proven by a study.

## When to use it

- The user asks to improve, redesign or build a screen.
- You fix a visual finding. It is then the problem list of step 4; skip the steps it does not touch, but never 1, 11 and 12.

A review without a fix request stays report-only.

## Procedure

Work on the rendered page with realistic data, at the main width first. For a new screen, the first render is the first version and the request says what must be readable.

Steps 6 to 10 change the screen, one at a time. After each, render again and look at the whole page: a better column can break the block below it. One pass through them is a round; do at most three, each for a problem you can name.

| Step | Do | Done when |
| --- | --- | --- |
| 1. Keep the first version | Capture the screen and its empty, error and all-normal states. List what must stay readable at a glance. Keep every later version | Captures and list exist |
| 2. Name the task | One sentence: who decides what here, and what is an exception. Mark guesses | It tells which block matters most |
| 3. Name the regions | List them in reading order; mark the one that leads | One leads, or you say why they are peers |
| 4. Find the problems | At most five, each with its cost to the user | Each has a cost. With none, stop: "no change" |
| 5. Rank and decide | Rank the facts: decides the task, supports it, reference. Rank the states by the harm of missing them. Run "Keep or drop": keep, demote, merge, move or remove | Every class has a decision, every moved fact a new home, every removed one a reason |
| 6. Order and split | Put the leading region first and sort its items by harm and deadline, unless they have their own order. Apply the merges and moves, then set column widths. For a new screen or redesign, first sketch two versions that differ in what leads | No region wraps ordinary lines beside one with free width |
| 7. Align | List the few vertical lines needed: outer left and right, column starts, one indent. Set them as `majors` in the grid profile, turn on `scripts/grid-overlay.js` ([grid.md](grid.md)) and move blocks onto them | Each region edge and text start is on a line or has a reason |
| 8. Space | Choose one value per role from the product's scale: inside an item, between items, groups and regions, page margin | Values rise with the level |
| 9. Size | Name the width rule of each group of controls, cards and columns: equal, hug, fill or fixed | Every group follows its one rule |
| 10. Emphasize | Weaken the neighbours of the leading item first. If that fails, strengthen it by position, space, weight, size, and a fill last (working default) | The loudest item of each region is the one that should lead |
| 11. Check the whole | Capture the other widths and the states of step 1. Answer its list from the new captures, without a click | Every answer is there; nothing outside the edit got worse |
| 12. Choose | Compare all versions side by side, the first included, at the same size and data, if possible judged by someone who did not make them. Deliver the best, not the last; when unsure, the earlier one | You can say what the user gains |

## Layout rules

- **Order.** Structure, then spacing, then sizes, then single pixels.
- **Groups.** Space outside a group is larger than inside, so a heading sits nearer to its own content than to what is above. Start near 2 to 1 between levels, such as 8, 16, 32 (working default). Around a framed card the gap may be smaller than its padding.
- **Roles.** Same role, same space; a higher level, a larger space. Equal padding on equal things is right; one value at every level hides the groups. Never vary padding for rhythm. Dense tables, calendars and toolbars may use one value.
- **Near misses.** Edges, gaps or widths a few pixels apart look like an error, even when both are on the grid. Make them equal, or a full step of the scale apart (working default).
- **Text starts.** Regions stacked on one left edge start their text on one line. Header actions end where the content ends; count the scrollbar.
- **Column split.** Measure the longest ordinary line on each side, give each side room for it, and the spare width to the leading region. Equal parts suit equal content.
- **Maximum width.** Cap reading text near 75 characters and a form near its longest field. Then add a column the task needs or leave the space empty; do not stretch rows away from their actions.
- **Control height.** One per row.
- **Cards.** One kind in a row: same width, height and inner positions. Different kinds: size by importance. Make a row of equal tiles above the task shallow, unless those numbers are the task.
- **Table columns.** Dates, states and numbers get the width of their longest value; names get the rest and a minimum. Columns of one kind are equal. Numbers align right.

| Buttons in one group | Width |
| --- | --- |
| Answers to one question, a stack, segments of one control | Equal, from the longest label (design systems disagree: some hug on wide screens) |
| Narrow panel or phone | Fill the container |
| Unrelated toolbar actions, text beside icon-only or quiet buttons, one label far longer | Hug the label, same padding |
| Same role with different padding, or fixed beside hug | An accident: choose one rule |

## Keep or drop

Ask once per class, such as all state badges of a table. Stop at the first answer that decides; if none does, keep the element as it is. The order is a working default.

1. Does it serve the task sentence? If not, move it to the screen that needs it, or remove it.
2. What would the user do differently after seeing it? If nothing, move it to the detail view, or remove it.
3. What happens if they miss it? If harm, loss or a missed deadline, it stays visible in words, however rare; 4 and 5 may still move it.
4. Is the same fact already in this view? Merge them beside the action.
5. Is it the same for the whole row, group or screen? Say it once at that level.
6. Is it the usual state? Keep its word and lower its emphasis. Design systems disagree on badges for healthy states; here the fill goes when most rows share the state.
7. Do users compare, filter or sort by it? Give it a column, filter or sort order.

**Two badges compete.** The stronger one, in this order (working default): does more harm when missed, needs this user now, has the earlier deadline, cannot be inferred, is rarer. The other goes one step down the ladder.

**Ladder.** Filled badge, tinted icon or dot with a word, plain word, muted word, another home (column, group heading, note, filter, detail view). Stop at the first step where the exceptions lead. The word goes last: never leave a bare symbol.

**Inverted emphasis.** Name the loudest item of each region and what the user must do about it. If "nothing", let the item lead that goes wrong when nobody acts: "Not approved, due today" outranks "Approved".

| Where | Keep strong | Quieter, with its word | Merge or move | Drop |
| --- | --- | --- | --- | --- |
| List | State that changes the next action | Usual state | State shared by a run of rows: group heading | Name of the list itself |
| Table | Exceptions, items waiting for this user | Usual and finished states | Reason for the whole row: under its title | Its copies in the cells |
| Card | One winner at most | Type, category, owner | Two badges on one fact: "Held: channel stopped" | Repeat of the title |
| Header | Abnormal or limiting state | Normal state | Child states: count and the worst | State shown beside it |
| Navigation | Count waiting for this user | Unread dot with a name | One count, equal to its page's | Zeros and totals |

## Do not overcorrect

The limits on a cut in [anti-slop.md](anti-slop.md) "Whole screen first" hold here too.

Layout. Do not:

- give all buttons of a page one width;
- remove a frame before larger space or a line does its work;
- make a dense work screen airy, so that less of the task is visible;
- fill cards to make them equal, or decorate to make the change visible;
- chase every off-scale value: fix those that break an edge or a level;
- change text or data to fit the layout without saying so;
- redesign the page when one region has the fault.

Trimming. Keep visible:

- the time, place or owner needed to act;
- signs that data is fresh, and that healthy, unknown and not loaded differ;
- errors and blocked states with their reasons, never only in a tooltip, menu or filter;
- edges of panes, buttons, filters and fields, navigation labels, column headings;
- the count of what is not shown, such as "+4".
