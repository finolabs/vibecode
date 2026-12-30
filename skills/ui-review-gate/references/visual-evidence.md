# Visual evidence

Enforcer for every rule in this file: agent judgment (advisory).

1. **Define the set.** Name each affected route, screen, slide, page, artifact state or chart, and the sizes at which users will see it. For each changed data region, capture the empty, loading and error states the product can reach, and place the changed screens side by side. Include other changed states, such as overflow, when they affect the review. For a change, capture the before and after revisions at matching states and sizes. For a new surface, record that no baseline exists.
2. **Get the actual output.** Accept existing captures if they cover the set and match the source revision. Otherwise capture with the approved method below. A mockup, moodboard or HTML source is not an image of the delivered result.
3. **Label and open.** Label each image with revision, surface, state and size. Include viewport or output dimensions and scale where they affect the read. Open each required image before scoring. Check that it shows the expected revision, content, state and size and that it is legible. Form a visual read before considering lint and measurement results. Use the matching source to trace what produced the image and to check claims.
4. **Zoom on small marks.** Inspect marks under 24 px (legend keys, hatches, markers, icons, stroke joins) in a 2 to 4x zoomed capture (the host's zoom action, or a capture at device scale 2 to 4) before saying the review is done.
5. **Grid captures.** In grid mode, take one capture with the grid on beside each grid-off delivery capture, labelled as such, at the same size and scroll position ([grid mode](grid.md)). Grid-on captures are evidence for grid findings only; the verdict reads the grid-off captures. During design, show the owner one component at a time with the grid on; the finished set goes once with the grid off.
6. **Block on a gap.** If a required image is missing, blank, unreadable or wrong, record **BLOCKED** for the visual verdict and list what to recapture. Do not approve the visual review. Report any source or runtime checks separately.

## Capture by surface

| Surface | Image evidence |
| --- | --- |
| Web page or web app | Use the repository's browser policy or its approved end-to-end tooling first. Otherwise use a host browser pane or extension against the project's local server, or attach over CDP to an already-running shared browser. This gate never launches a private browser, including via Playwright or Puppeteer. |
| Native app | Capture only the app's own window, from an authorized simulator or emulator or with an OS window screenshot. Include the device size and relevant state. |
| Slides | Use the authoring tool's native export for each affected slide at presentation size. Inspect every slide in scope, not just thumbnails or the cover. |
| Artifacts | Render each affected page or state with its native renderer at the delivery size. For HTML, use the web capture rule above. |
| Charts and dashboards | Export or capture the chart with real data at its embedded and delivery sizes. Include its surrounding labels and legend where they affect interpretation. For an interactive chart use the capture rule for its host surface. |

## Optional references

Pass the spec or moodboard the user supplied with the source and captures. Name the relevant section, slide or frame in the review brief. Use the **spec** to check constraints and acceptance criteria. Use the **moodboard** to check direction, such as density, contrast or tone. Do not treat a moodboard as a layout to copy or use it to waive a spec constraint. Without either, judge against the task and the existing design system. Record which reference informed the verdict.
