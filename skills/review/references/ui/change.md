# Before you change a screen

Read it first in every run that changes a screen, on any route. Enforcer: agent judgment (advisory).

## Limits

- Every fact and action stays reachable; list what moved and where.
- Invent no data, and say so when a text changes to fit the layout.
- Keep the contrast thresholds and the brand.
- Stop before the screen is bare: what [anti-slop.md](anti-slop.md) "Whole screen first" says a cut keeps, stays.
- Take ideas from a reference, never its pictures, text or code. Sign in nowhere and accept no terms to collect one.
- Replace an unopened reference with one you can inspect, using supplied or local references when offline, and describe only what you opened.
- Without an image reader, work from source and measurements. The comparison with references and every look nobody opened stay unverified.

## Constraints and evidence

Each mode file lists its constraints; the user and the change's goal may add more. After a fix, prove each one:

| Constraint | Proof |
| --- | --- |
| Desktop layout unchanged | Screenshots at 1440 CSS px before and after, compared |
| API calls unchanged | Network requests before and after the same user steps with the same synthetic inputs, compared by method, path, query parameter names and values, request body field names and values, and the number of each request. Compare values in memory; the evidence keeps only names, counts and an equal or different result per field, never values, cookies or headers |
| Field order unchanged | The ordered list of form field names from `scripts/ui/fields.js`, before and after |

When joining tabs, walk the same tasks before and after and record any clicks the change adds.

A constraint the gate cannot prove is reported as **unverified**, never as kept.
