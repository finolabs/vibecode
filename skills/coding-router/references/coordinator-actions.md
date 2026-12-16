# Coordinator action matrix

Use this matrix within the routing, review and merge rules. `delegate` "Keep or hand off" owns the host role in `auto` and the offer rules in `suggest` and `manual`. Run the `/advisor goal` proportion check and the required acceptance and finish scans when they apply.

| Class | Rule | Enforcer |
| --- | --- | --- |
| Do | Build context, interview the owner, write the spec, brief and dispatch assigned work and reviews. Accept on receipts, record the verdict once, report it briefly and route `REWORK`. Merge only with authority or `AUTO-MERGE OK` at the exact head. Answer from recorded decisions and save the handover at the compaction threshold. | Agent judgment, advisory. `ledger.py finish` checks receipts and `merge_check.py` checks merges. |
| Propose, then wait | A session, pull request or spec outside the assigned work; growing the scope; an advisor or committee nobody asked for and no rule requires; an owner-only choice; a change to shared settings. | Agent judgment, advisory. A host permission rule that asks before `start_session` or a pull request is created is the user's to add; the plugin recommends it and never writes it |
| Hand off | In `auto`, delegate plans, task lists, implementation, tests, reviews, fixes and conflict resolution. Follow `delegate` for media, office files and exceptions. Give a failing test's gate and head to its runner. Route benchmark or source research to a cheaper runner and synthesize when asked. | The opt-in Claude Code auto gate checks covered actions. Other role boundaries are advisory (agent judgment). |
| Do not do | Wake on a timer only to see whether work finished; reopen a child's transcript or event list when its note answers the question; repeat a check or a ledger write on an unchanged head beyond the steps the rules already require; review again an accepted head with no new head, missing evidence or conflicting evidence. | Agent judgment, advisory |

Measured in the analysis behind this matrix (847 turns of one coordinator session over three days): dispatch, accept, merge, reply from a decision, propose a session, hand off reading and fixing, no timer wakes, no transcript pickup. Every other action in the matrix (the handover, research by a cheaper runner, shared settings, re-review) is reasoned, not measured.
