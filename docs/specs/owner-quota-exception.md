# Owner quota exception

Status: implemented; for 0.4.1, with local fixtures and live delivery unverified.

[Quota probe](../rules/exceptions.md#quota-probe) governs the exception. With the quota probe on, `route_pick.py pick --quota-exception <install>` and `ledger.py start --quota-exception <install> --route-by user --reason user-choice` can use the named install below its threshold (its weekly floor for a weekly window, otherwise the machine setting `quota_probe.reserve`, which defaults to 5%). Pass the exact tuple the pick returns. Zero quota, a live rate-limit marker and a recorded quota finish still refuse the run. Reviews, independence, same-family review fallback and merge authority keep their ordinary rules.

## Typed turn

On Claude Code, a separate, silent `UserPromptSubmit` hook runs through the fixed plugin launcher in every delegation mode, including with the auto gate off. The quota and host role hooks use one prompt reader. It recognizes `/delegate` and `/finolabs-vibecode:delegate` with optional arguments, including the host's matching command tags. A `/delegate host <task>` can grant both exceptions. An ordinary `/delegate` grants only the quota exception. Agent judgment takes the allowed install from the rest of the owner's prompt.

The quota hook keeps only a session digest, a turn digest and a time under the private data root. Every later turn removes the mark. Skill calls, framed messages and notices confer no exception and preserve the current turn. The reader ignores events sourced from `system`, `loop_wakeup`, `schedule_wakeup` and `poll_event`. With `user`, `sdk`, an unknown source or no source, it reads from the first character. It cannot tell who typed a new session's first prompt. If the host omits `source`, an agent-scheduled self-prompt starting with `/delegate` can also look typed.

## Away decision

`afk.py log --kind decision --reason <why> --quota-install <install>` records a grant for a live lease and its covered repository. A pick can preview the grant. The first matching start spends it in the same ledger record that identifies the exception as `afk`. A typed start records `owner` and the mark can cover further runs on the allowed install in that turn. Turning probing off keeps cached delegation thresholds in force and prevents either source from being used.

## Reading the cache

Identical windows, fractions and resets for installs of one family produce a same-account or workspace warning. It adds no stored data and leaves routing verdicts intact. Claude readings containing only weekly groups leave 5-hour availability unknown. A role without an explicit model pin is eligible for the ordinary preference among equal installs with comparable readings.
