# audit mode

Runs for a new page or a change to design tokens, or when the user asks for a design audit. Enforcer: agent judgment, advisory.

## Steps

1. **Whole screen and hierarchy.** Start from "Whole screen first" in [anti-slop.md](anti-slop.md), which runs for every changed screen, not only in this mode. Then answer the hierarchy question for the whole screen: does the eye land first on what matters most, or do competing emphasis, empty space that carries no meaning or inconsistent alignment pull it away? Report each problem with a screenshot reference and the element and file.
2. **Read the existing system.** From the code, list the spacing scale, type scale and colour set the UI already uses (tokens, Tailwind config, CSS custom properties, repeated literal values), with counts of one-off values.
3. **Propose a system** of at most five primary colours, not counting semantic colours (error, warning, success, info) and the neutral greys, built from what already exists, with the spacing and type scales it keeps or merges. Every text and component pair it proposes meets the contrast thresholds of `accessibility.md`.
4. **Stop for approval.** Ask the user to approve, change or reject the proposed system. Nothing is redesigned on it before the user approves it. A change inside the existing tokens needs no such stop: it takes a route of `review.md` "Choose the route".

A redesign that uses only the approved system is a separate step, run only on request, by the New look route; `frontend-design` may help with it when the user has installed it ([companions.md](companions.md)).

## Defaults

- No gradients: a default that the repository's own design rules or the user can turn off, not a rule. Say which applies.

## Output

The hierarchy problems as the mode's findings table, then the existing system, then the proposed system, then the approval question.
