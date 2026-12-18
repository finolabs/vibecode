# Feature: instruction-check (user scope)

Needs: nothing beyond user setup.

Follow [interview.md](../interview.md) for the separate approval.

Explain the data and retention, then ask G10 as a separate question: "Let your AI provider review your saved instructions during setup checks?"
Yes: Save the instruction-check opt-in and today's date. Send selected lines from files telling AI how to behave, excluding secret/path matches, to the small host model under that provider’s retention.
No: Record off; the agent assesses those items itself. Ask later.
Undo: Set Instruction check to off through setup.
Choices: "Yes, allow instruction-line checks" / "No, keep those checks off".

In Advanced a yes does not follow from any other answer. In Default the screen must list this exact opt-in and its effect before its one yes. After conversion use `settings_setup.py set instruction_check` with `enabled` and today's ISO date, following [Write converted settings](../machine-settings.md#write-converted-settings). On a legacy install record `- Instruction check: on (<DD/MM/YYYY>)` under `## Instruction check`; no records `off`. An old `## Route judgment` is not read; `matrix_setup.py migrate` moves it (matrix.md).
